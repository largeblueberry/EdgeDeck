#!/usr/bin/env python3
"""GPU가 없는 보드(라즈베리파이)에서 ONNX 모델의 추론 속도와 온도, CPU 클럭을 함께 잰다. 보드에서 실행한다.

  python3 bench_cpu.py run models/yolo26n.onnx --seconds 30 --fps 5 --cpu-load 2

재는 방법(간격, 부하, 통계)은 Jetson용 bench.py의 것을 그대로 쓴다. 다른 것은 추론을 돌리는 ONNX Runtime(CPU)과 보드 값을 읽는 곳이다.
실험실이 이 파일을 임시 폴더로 보내 돌리고 지운다. 결과는 파일로 남기지 않고 마지막 줄에 JSON으로 낸다.
onnxruntime은 시스템에 없으면 홈 폴더의 가상환경에서 찾는다. 새로 설치하지 않는다.
"""
import argparse
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import bench

SWITCHED = "EDGEDECK_BENCH_SWITCHED"  # 가상환경의 Python으로 이미 한 번 바꿨다
ARM_CLOCK = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
UNDER_VOLTAGE, HOT = 0b0001, 0b1110  # vcgencmd get_throttled: 0 전압 부족, 1 클럭 제한, 2 속도 제한, 3 온도 제한
SINCE_BOOT = 16  # 같은 뜻의 값이 16비트 위에 "부팅한 뒤 한 번이라도"로 있다


# --- onnxruntime이 있는 Python 찾기 ---

def find_python(home):
    """onnxruntime이 설치된 가상환경의 Python. 없으면 None."""
    for config in sorted((*home.glob("*/pyvenv.cfg"), *home.glob("*/*/pyvenv.cfg"))):
        python = config.parent / "bin" / "python"
        if python.exists() and any(config.parent.glob("lib/python*/site-packages/onnxruntime/__init__.py")):
            return python
    return None


def use_onnxruntime():
    if importlib.util.find_spec("onnxruntime"):
        return
    python = None if os.environ.get(SWITCHED) else find_python(Path.home())
    if python is None:
        raise RuntimeError("이 보드에 추론을 돌릴 onnxruntime이 없습니다. 보드의 터미널에서 아래 두 줄을 실행한 뒤 다시 재세요.\n"
                           "python3 -m venv ~/lab-venv\n~/lab-venv/bin/pip install onnxruntime")
    os.environ[SWITCHED] = "1"
    os.execv(str(python), [str(python), *sys.argv])


# --- 추론 ---

def read_precision(path, input_type):
    """INT8로 줄인 모델은 입력이 float여도 안에 양자화 연산이 있다."""
    data = path.read_bytes()
    if any(name in data for name in (b"QuantizeLinear", b"QLinearConv", b"ConvInteger")):
        return "int8"
    return "fp16" if input_type == "tensor(float16)" else "fp32"


class Inference:
    """bench.run_paced가 부르는 실행기. 입력은 무작위 값이다."""

    TYPES = {"tensor(float)": "float32", "tensor(float16)": "float16", "tensor(uint8)": "uint8", "tensor(int8)": "int8"}

    def __init__(self, path):
        import numpy as np
        import onnxruntime as ort

        options = ort.SessionOptions()
        self.threads = options.intra_op_num_threads = os.cpu_count()
        try:
            self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        except Exception as error:  # onnxruntime은 오류 종류마다 다른 예외를 낸다
            raise RuntimeError(f"모델을 읽지 못했습니다: {str(error)[:300]}") from None
        self.engine = f"ONNX Runtime {ort.__version__} CPU"
        inputs = self.session.get_inputs()
        self.feed = {}
        for item in inputs:
            if item.type not in self.TYPES or not all(isinstance(size, int) and size > 0 for size in item.shape):
                raise RuntimeError(f"크기가 정해진 이미지 입력만 잴 수 있습니다. 이 모델의 입력: {item.name} {item.shape} {item.type}")
            top = 1 if "float" in item.type else 100
            self.feed[item.name] = (np.random.rand(*item.shape) * top).astype(self.TYPES[item.type])
        self.input_type = inputs[0].type
        self.input_shape = "x".join(map(str, inputs[0].shape))

    def run(self):
        start = time.perf_counter()
        self.session.run(None, self.feed)
        return (time.perf_counter() - start) * 1000


# --- 보드 값 ---

def read_cpu_times():
    """(쓴 시간, 전체 시간). 두 번 읽어 뺀 값의 비율이 사용률이다."""
    numbers = [int(value) for value in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    return sum(numbers) - numbers[3] - numbers[4], sum(numbers)


def read_temperature():
    found = []
    for zone in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            found.append(int(zone.read_text()) / 1000)
        except (OSError, ValueError):
            continue
    return max(found) if found else None


def read_used_mb():
    values = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    return (int(values["MemTotal"].split()[0]) - int(values["MemAvailable"].split()[0])) // 1024


def ask_firmware(*question):
    """라즈베리파이에만 있는 vcgencmd의 답에서 = 뒤의 값. 읽을 수 없으면 None."""
    if not shutil.which("vcgencmd"):
        return None
    try:
        output = subprocess.run(["vcgencmd", *question], capture_output=True, text=True, timeout=5).stdout
        return int(output.strip().split("=")[1], 0)
    except (OSError, IndexError, ValueError, subprocess.TimeoutExpired):
        return None


def read_limits():
    """라즈베리파이가 스스로 속도를 낮췄는지. 읽을 수 없으면 0이 아니라 None."""
    return ask_firmware("get_throttled")


def read_clock_mhz():
    """실제 클럭. 리눅스가 보여 주는 값은 요청한 값이라, 펌웨어가 열 때문에 낮춘 것이 안 보일 수 있다."""
    real = ask_firmware("measure_clock", "arm")
    return real // 10**6 if real else int(ARM_CLOCK.read_text()) // 1000


class Monitor:
    """측정하는 동안 1초마다 보드 값을 모은다."""

    def __enter__(self):
        self.samples, self.done = [], threading.Event()
        self.before = read_cpu_times()
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        return self

    def _read(self):
        while not self.done.wait(1):
            try:
                used, total = read_cpu_times()
                sample = {"temp_c": read_temperature(), "ram_mb": read_used_mb(), "limits": read_limits(),
                          "cpu_pct": 100 * (used - self.before[0]) / max(1, total - self.before[1]),
                          "cpu_mhz": read_clock_mhz()}
            except (OSError, ValueError, KeyError):
                continue
            self.before = used, total
            if sample["temp_c"] is not None:
                self.samples.append((time.monotonic(), sample))

    def __exit__(self, *_):
        self.done.set()
        self.thread.join(timeout=6)

    def between(self, start, end):
        return [value for when, value in self.samples if start <= when <= end]


def explain_limits(before, after, during):
    """재는 동안 속도를 낮춘 이유들. 아무 일도 없었으면 빈 목록, 읽지 못했으면 None."""
    if before is None or after is None:
        return None
    seen = (after & ~before) >> SINCE_BOOT  # 1초 사이에 지나간 것도 부팅 뒤 기록에는 남는다
    for value in during:
        seen |= value or 0
    return [name for name, bits in (("전압 부족", UNDER_VOLTAGE), ("발열", HOT)) if seen & bits]


# --- 재기 ---

def measure(path, seconds, fps, cpu_load):
    limits = read_limits()
    with Monitor() as monitor:
        time.sleep(3.5)
        idle_end = time.monotonic()
        inference = Inference(path)
        with bench.CpuLoad(cpu_load, seconds):
            bench.run_paced(inference, fps, 3)  # 처음 몇 번은 느리다. 클럭도 자리 잡게 한다
            start = time.monotonic()
            runs, skipped = bench.run_paced(inference, fps, seconds)
            end = time.monotonic()
    idle, busy = monitor.between(0, idle_end), monitor.between(start, end)
    if not idle or not busy:
        raise RuntimeError("보드의 온도와 클럭을 읽지 못했습니다.")
    latencies = [ms for _, ms in runs]
    average = sum(latencies) / len(latencies)
    return inference, {
        "mean_ms": round(average, 3),
        "median_ms": round(bench.percentile(latencies, 0.5), 3),
        "p99_ms": round(bench.percentile(latencies, 0.99), 3),
        "max_ms": round(max(latencies), 3),
        "runs": len(latencies),
        "budget_pct": round(average * fps / 10) if fps else None,
        "skipped_frames": skipped,
        "throughput_fps": round(len(latencies) / (end - start), 1),
        "input": inference.input_shape,
        "temp_c_start": idle[0]["temp_c"],
        "temp_c_max": max(sample["temp_c"] for sample in busy),
        "ram_mb_idle": round(bench.mean(idle, "ram_mb")),
        "ram_mb_max": max(sample["ram_mb"] for sample in busy),
        "cpu_pct_idle": round(bench.mean(idle, "cpu_pct")),  # 재기 전부터 다른 프로그램이 쓰던 CPU
        "cpu_pct": round(bench.mean(busy, "cpu_pct")),
        "cpu_mhz_mean": round(bench.mean(busy, "cpu_mhz")),
        "slowed_by": explain_limits(limits, read_limits(), [sample["limits"] for sample in busy]),
        "timeline": bench.to_timeline(runs, monitor.samples, start, end),
    }


def read_model_name():
    try:
        return Path("/proc/device-tree/model").read_text().strip("\0 \n")
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser(description="ONNX Runtime(CPU) 추론 측정")
    parser.add_argument("action", choices=["run"])  # 도는 측정을 찾는 표시이기도 하다(boards.FIND_BENCH)
    parser.add_argument("onnx", type=Path, help="홈 폴더에서 본 모델의 위치")
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--fps", type=float, default=0, help="0이면 쉬지 않고 돌린다")
    parser.add_argument("--cpu-load", type=int, default=0, help="함께 100%%로 채울 CPU 코어 수")
    args = parser.parse_args()
    path = Path.home() / args.onnx
    if not path.is_file():
        raise RuntimeError(f"모델이 없습니다: {args.onnx}")
    if args.seconds < 5:
        raise RuntimeError("5초 이상 재야 합니다.")
    if subprocess.run(["pgrep", "-f", "[i]nfer_node.py"], stdout=subprocess.DEVNULL).returncode == 0:
        raise RuntimeError("배포한 추론 프로그램이 돌고 있어 값이 틀어집니다. EdgeDeck에서 멈춘 뒤 다시 재세요.")
    use_onnxruntime()

    board = {**bench.read_board(), "모델": read_model_name()}
    inference, measured = measure(path, args.seconds, args.fps, args.cpu_load)
    print(json.dumps({
        "measured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": path.stem,
        "precision": read_precision(path, inference.input_type),
        "engine": inference.engine,
        "threads": inference.threads,
        "seconds": args.seconds,
        "target_fps": args.fps or None,
        "cpu_load_cores": args.cpu_load,
        "board": board,
        "measured": measured,
    }, ensure_ascii=False))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("측정을 멈춤"))  # 켜 둔 CPU 부하를 정리하고 끝낸다
    try:
        main()
    except RuntimeError as error:
        sys.exit(str(error))
