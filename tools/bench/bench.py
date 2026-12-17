#!/usr/bin/env python3
"""ONNX 모델의 TensorRT 추론 속도와 발열·전력·메모리를 함께 잰다. 보드에서 실행한다.

  python3 bench.py models/yolo26n.onnx                    FP16, 30초
  python3 bench.py models/yolo26n.onnx --precision fp32
  python3 bench.py models/yolo26n.onnx --fps 30           1초에 30번만 추론
  python3 bench.py models/yolo26n.onnx --fps 30 --cpu-load 4 --seconds 600
                                                          CPU 코어 4개를 함께 채우고 10분
  python3 bench.py models/yolo26n.onnx --cpu-load 6 --seconds 600
                                                          최대 속도 + CPU 전부. 가장 나쁜 조건

모델 추론만 잰다 (입력은 무작위 값). 카메라 읽기, 전처리, 후처리는 들어가지 않는다.
--fps가 없으면 쉬지 않고 돌려 최대 속도를 잰다. 부하가 낮으면 보드가 GPU 클럭을 내려
한 번의 추론이 더 느려지므로, 실제 작업의 지연은 --fps로 잰다.
엔진이 없으면 먼저 만든다. 몇 분 걸리고, 한 번 만들면 다시 쓴다.
"""
import argparse
import ctypes
import json
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

TRTEXEC = "/usr/src/tensorrt/bin/trtexec"
OC_COUNTERS = "hwmon*/oc*_event_cnt"  # 과전류 때문에 속도를 제한한 횟수. 부팅하면 0부터 다시 센다
LIBCUDART = "/usr/local/cuda/lib64/libcudart.so"
GPU_CLOCK = Path("/sys/class/devfreq/17000000.gpu/cur_freq")
BOARD_CHECK = Path(__file__).resolve().parent.parent / "board_check" / "board_check.py"
RESULTS = Path(__file__).resolve().parent / "results"


def run_trtexec(*options):
    result = subprocess.run([TRTEXEC, *options], capture_output=True, text=True)
    output = result.stdout + result.stderr
    if result.returncode != 0 or "PASSED" not in output:
        errors = [line for line in output.splitlines() if "[E]" in line] or output.splitlines()[-15:]
        raise RuntimeError("trtexec 실패:\n" + "\n".join(errors))
    return output


def ensure_engine(onnx, precision):
    """엔진이 있으면 그대로 쓰고, 없거나 모델보다 오래됐으면 만든다."""
    engine = onnx.with_name(f"{onnx.stem}_{precision}.engine")
    if engine.exists() and engine.stat().st_mtime >= onnx.stat().st_mtime:
        return engine
    print(f"엔진을 만드는 중 ({precision}). 몇 분 걸립니다", file=sys.stderr, flush=True)
    partial = engine.with_suffix(".partial")  # 도중에 끊겨도 반쪽 엔진을 쓰지 않게 한다
    options = [f"--onnx={onnx}", f"--saveEngine={partial}", "--skipInference"]
    if precision == "fp16":
        options.append("--fp16")
    run_trtexec(*options)
    partial.rename(engine)
    return engine


def parse_trtexec(output):
    def find(pattern):
        match = re.search(pattern, output)
        if not match:
            raise RuntimeError(f"trtexec 출력에서 값을 찾지 못함: {pattern}")
        return match.group(1)

    def number(pattern):
        return float(find(pattern))

    latency = r"\] Latency: .*?"
    return {
        "mean_ms": number(latency + r"mean = ([\d.]+) ms"),
        "median_ms": number(latency + r"median = ([\d.]+) ms"),
        "p99_ms": number(latency + r"percentile\(99%\) = ([\d.]+) ms"),
        "throughput_fps": number(r"Throughput: ([\d.]+) qps"),
        "input": find(r"Input binding for \S+ with dimensions (\S+)"),
    }


def parse_tegrastats(line):
    cores = [int(value) for value in re.findall(r"(\d+)%@", line.split("CPU [")[1].split("]")[0])]
    return {
        "power_w": int(re.search(r"VDD_IN (\d+)mW", line).group(1)) / 1000,
        "temp_c": float(re.search(r"tj@([\d.]+)C", line).group(1)),
        "ram_mb": int(re.search(r"RAM (\d+)/", line).group(1)),
        "gpu_pct": int(re.search(r"GR3D_FREQ (\d+)%", line).group(1)),
        "cpu_pct": sum(cores) / len(cores),
    }


class CpuLoad:
    """SLAM·Nav2 대신 CPU 코어를 정해진 개수만큼 100%로 채운다."""

    def __init__(self, cores, seconds):
        # 연결이 끊겨 이 프로그램이 죽어도 부하가 남지 않게 timeout으로 감싼다
        self.command = ["timeout", str(seconds + 60), sys.executable, "-c", "while True: pass"]
        self.cores = cores
        self.processes = []

    def __enter__(self):
        self.processes = [subprocess.Popen(self.command) for _ in range(self.cores)]

    def __exit__(self, *args):
        for process in self.processes:
            process.terminate()
            process.wait()


def read_overcurrent():
    """세는 파일이 없으면 0이 아니라 None. "없었다"와 "재지 못했다"를 구분한다."""
    counters = list(Path("/sys/class/hwmon").glob(OC_COUNTERS))
    return sum(int(path.read_text()) for path in counters) if counters else None


class Monitor:
    """측정하는 동안 tegrastats를 0.5초마다 읽어 모은다."""

    def __enter__(self):
        self.samples = []  # (시각, 값)
        self.process = subprocess.Popen(["tegrastats", "--interval", "500"], stdout=subprocess.PIPE, text=True)
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        return self

    def _read(self):
        for line in self.process.stdout:
            try:
                sample = {**parse_tegrastats(line), "gpu_mhz": int(GPU_CLOCK.read_text()) // 10**6}
                self.samples.append((time.monotonic(), sample))
            except (AttributeError, IndexError, ValueError, ZeroDivisionError, OSError):
                continue  # 잘리거나 값이 빠진 줄은 버린다

    def __exit__(self, *args):
        self.process.terminate()
        self.process.wait()
        self.thread.join(timeout=2)

    def between(self, start, end):
        return [value for when, value in self.samples if start <= when <= end]


def mean(samples, key):
    return sum(sample[key] for sample in samples) / len(samples)


class Inference:
    """한 번씩 추론하는 실행기. trtexec에는 간격을 두고 돌리는 기능이 없어 따로 둔다."""

    TO_GPU, TO_CPU = 1, 2  # cudaMemcpy의 방향

    def __init__(self, engine):
        import numpy as np
        import tensorrt as trt

        self.cuda = ctypes.CDLL(LIBCUDART)
        runtime = trt.Runtime(trt.Logger(trt.Logger.ERROR))
        self.engine = runtime.deserialize_cuda_engine(engine.read_bytes())
        if self.engine is None:
            raise RuntimeError(f"엔진을 읽지 못함: {engine}")
        self.context = self.engine.create_execution_context()
        self.stream = ctypes.c_void_p()
        self._check(self.cuda.cudaStreamCreate(ctypes.byref(self.stream)))
        self.inputs, self.outputs = [], []  # (GPU 주소, CPU 배열)
        for index in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(index)
            shape = tuple(self.engine.get_tensor_shape(name))
            if min(shape, default=1) < 0:
                raise RuntimeError(f"크기가 정해지지 않은 입출력은 지원하지 않음: {name} {shape}")
            array = np.zeros(shape, trt.nptype(self.engine.get_tensor_dtype(name)))
            pointer = ctypes.c_void_p()
            self._check(self.cuda.cudaMalloc(ctypes.byref(pointer), ctypes.c_size_t(array.nbytes)))
            self.context.set_tensor_address(name, pointer.value)
            if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                array[...] = np.random.rand(*shape)
                self.inputs.append((pointer, array))
                self.input_shape = "x".join(map(str, shape))
            else:
                self.outputs.append((pointer, array))

    @staticmethod
    def _check(code):
        if code != 0:
            raise RuntimeError(f"CUDA 오류 {code}")

    def _copy(self, target, source, size, direction):
        self._check(self.cuda.cudaMemcpy(target, source, ctypes.c_size_t(size), direction))

    def run(self):
        """입력 복사 → 추론 → 출력 복사. 걸린 시간을 ms로 돌려준다."""
        start = time.perf_counter()
        for pointer, array in self.inputs:
            self._copy(pointer, ctypes.c_void_p(array.ctypes.data), array.nbytes, self.TO_GPU)
        if not self.context.execute_async_v3(self.stream.value):
            raise RuntimeError("추론 실패")
        self._check(self.cuda.cudaStreamSynchronize(self.stream))
        for pointer, array in self.outputs:
            self._copy(ctypes.c_void_p(array.ctypes.data), pointer, array.nbytes, self.TO_CPU)
        return (time.perf_counter() - start) * 1000


def run_paced(inference, fps, seconds):
    """1/fps초마다 한 번씩 추론한다. fps가 없으면 쉬지 않고 돌린다. 늦으면 밀린 만큼 몰아서 돌리지 않고 다음 차례부터 맞춘다.

    (끝난 시각, 걸린 ms) 목록과 건너뛴 횟수를 돌려준다.
    """
    period = 1 / fps if fps else 0
    runs = []
    skipped = 0
    start = due = time.perf_counter()
    while due - start < seconds:
        time.sleep(max(0, due - time.perf_counter()))
        elapsed_ms = inference.run()
        runs.append((time.monotonic(), elapsed_ms))
        if not period:
            due = time.perf_counter()
            continue
        due += period
        while due < time.perf_counter():
            due += period
            skipped += 1
    return runs, skipped


def percentile(values, ratio):
    return sorted(values)[int(len(values) * ratio)]


def to_timeline(runs, samples, start, end, step=30):
    """오래 돌리는 동안 느려지는지 보려고 30초마다 한 줄로 줄인다."""
    rows = []
    begin = start
    while begin < end:
        stop = begin + step
        latencies = [ms for when, ms in runs if begin <= when < stop]
        board = [value for when, value in samples if begin <= when < stop]
        if latencies and board:
            rows.append({
                "from_s": round(begin - start),
                "mean_ms": round(sum(latencies) / len(latencies), 2),
                "p99_ms": round(percentile(latencies, 0.99), 2),
                "temp_c_max": max(sample["temp_c"] for sample in board),
                "gpu_mhz_mean": round(mean(board, "gpu_mhz")),
                "power_w_mean": round(mean(board, "power_w"), 2),
                "cpu_pct": round(mean(board, "cpu_pct")),
            })
        begin = stop
    return rows


def measure_paced(engine, seconds, fps, cpu_load):
    overcurrent = read_overcurrent()
    with Monitor() as monitor:
        time.sleep(3)
        idle_end = time.monotonic()
        inference = Inference(engine)
        with CpuLoad(cpu_load, seconds):
            run_paced(inference, fps, 3)  # 클럭이 이 부하에 맞춰 자리 잡게 한다
            start = time.monotonic()
            runs, skipped = run_paced(inference, fps, seconds)
            end = time.monotonic()
    latencies = [ms for _, ms in runs]
    average = sum(latencies) / len(latencies)
    return {
        "mean_ms": round(average, 3),
        "median_ms": round(percentile(latencies, 0.5), 3),
        "p99_ms": round(percentile(latencies, 0.99), 3),
        "max_ms": round(max(latencies), 3),
        "budget_pct": round(average * fps / 10) if fps else None,  # 한 프레임 시간 중 추론이 쓰는 비율
        "skipped_frames": skipped,
        "overcurrent_events": None if overcurrent is None else read_overcurrent() - overcurrent,
        "throughput_fps": round(len(latencies) / (end - start), 1),
        "input": inference.input_shape,
        **summarize(monitor.between(0, idle_end), monitor.between(start, end)),
        "timeline": to_timeline(runs, monitor.samples, start, end),
    }


def measure(engine, seconds):
    with Monitor() as monitor:
        time.sleep(3)
        idle_end = time.monotonic()
        output = run_trtexec(f"--loadEngine={engine}", f"--duration={seconds}", "--warmUp=2000")
        end = time.monotonic()
    idle = monitor.between(0, idle_end)
    # 엔진을 읽는 시간과 끝난 뒤의 값을 빼고, 추론하던 구간만 쓴다
    busy = monitor.between(end - seconds, end - 1)
    return {**parse_trtexec(output), **summarize(idle, busy)}


def summarize(idle, busy):
    if not idle or not busy:
        raise RuntimeError("tegrastats 값을 모으지 못함")
    return {
        "power_w_mean": round(mean(busy, "power_w"), 2),
        "power_w_idle": round(mean(idle, "power_w"), 2),
        "temp_c_start": idle[0]["temp_c"],
        "temp_c_max": max(sample["temp_c"] for sample in busy),
        "ram_mb_max": max(sample["ram_mb"] for sample in busy),
        "ram_mb_idle": round(mean(idle, "ram_mb")),
        "gpu_pct": round(mean(busy, "gpu_pct")),
        "cpu_pct": round(mean(busy, "cpu_pct")),
        "gpu_mhz_mean": round(mean(busy, "gpu_mhz")),
        "samples": len(busy),
    }


def read_board():
    """어떤 상태의 보드에서 쟀는지 함께 남긴다."""
    # 통과하지 못한 항목이 있으면 종료 코드가 1이므로, 종료 코드 대신 출력으로 판단한다
    result = subprocess.run([sys.executable, BOARD_CHECK, "--json"], capture_output=True, text=True)
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"보드 상태를 읽지 못함 ({BOARD_CHECK}):\n{result.stderr.strip()}")
    # 전원 모드를 일부러 바꿔 재기도 하므로 멈추지 않고 알리기만 한다
    for item in report["checks"]:
        if not item["ok"]:
            print(f"기준과 다름: {item['name']} = {item['value']}", file=sys.stderr, flush=True)
    return {"ok": report["ok"], **{item["name"]: item["value"] for item in report["checks"]}}


def to_row(result):
    m = result["measured"]
    if result["target_fps"] or result["cpu_load_cores"]:
        cells = [
            result["measured_at"][:10], result["model"], result["precision"].upper(), result["board"]["전원 모드"],
            f"{result['target_fps']:g}" if result["target_fps"] else f"최대 ({m['throughput_fps']:.0f})", str(result["cpu_load_cores"]), str(result["seconds"]), f"{m['mean_ms']:.2f} / {m['p99_ms']:.2f} / {m['max_ms']:.2f}",
            f"{m['budget_pct']}%" if result["target_fps"] else "-", str(m["skipped_frames"]), str(m["gpu_mhz_mean"]), str(m["cpu_pct"]),
            f"{m['power_w_mean']:.1f}", f"{m['temp_c_start']:.0f} → {m['temp_c_max']:.0f}", "안 잼" if m["overcurrent_events"] is None else str(m["overcurrent_events"]),
        ]
        return "| " + " | ".join(cells) + " |"
    cells = [
        result["measured_at"][:10], result["model"], result["precision"].upper(), m["input"],
        result["board"]["전원 모드"], f"{m['mean_ms']:.2f} / {m['p99_ms']:.2f}", f"{m['throughput_fps']:.0f}",
        f"{m['gpu_pct']} / {m['cpu_pct']}", f"{m['ram_mb_max']} (대기 {m['ram_mb_idle']})",
        f"{m['power_w_mean']:.1f} (대기 {m['power_w_idle']:.1f})", f"{m['temp_c_start']:.0f} → {m['temp_c_max']:.0f}",
    ]
    return "| " + " | ".join(cells) + " |"


def main():
    parser = argparse.ArgumentParser(description="TensorRT 추론 측정")
    parser.add_argument("onnx", type=Path)
    parser.add_argument("--precision", choices=["fp16", "fp32"], default="fp16")
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--fps", type=float, help="1초에 이 횟수만큼만 추론한다. 없으면 쉬지 않고 돌린다")
    parser.add_argument("--cpu-load", type=int, default=0, choices=range(0, 7), help="함께 100%%로 채울 CPU 코어 수")
    args = parser.parse_args()
    if not args.onnx.is_file():
        parser.error(f"모델이 없음: {args.onnx}")
    if args.seconds < 5:
        parser.error("--seconds는 5 이상")
    if args.fps is not None and not 1 <= args.fps <= 1000:
        parser.error("--fps는 1에서 1000 사이")

    engine = ensure_engine(args.onnx, args.precision)
    result = {
        "measured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": args.onnx.stem,
        "precision": args.precision,
        "seconds": args.seconds,
        "target_fps": args.fps,
        "cpu_load_cores": args.cpu_load,
        "board": read_board(),
        "measured": measure_paced(engine, args.seconds, args.fps, args.cpu_load) if args.fps or args.cpu_load else measure(engine, args.seconds),
    }
    RESULTS.mkdir(exist_ok=True)
    name = f"{result['measured_at'][:19].replace(':', '')}_{result['model']}_{args.precision}{f'_{args.fps:g}fps' if args.fps else ''}{f'_cpu{args.cpu_load}' if args.cpu_load else ''}.json"
    (RESULTS / name).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(to_row(result))


if __name__ == "__main__":
    # 밖에서 멈추라고 하면 바로 죽지 않고, 켜 둔 부하와 tegrastats를 정리한 뒤 끝낸다
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("측정을 멈춤"))
    try:
        main()
    except RuntimeError as error:
        sys.exit(str(error))
