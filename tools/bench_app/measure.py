"""실험실이 보드와 결과 파일로 하는 일. 화면 코드는 app.py에 있다.

보드 접속(SSH), 보드 주소, 데이터 폴더는 Jetson Ops와 같은 것을 쓴다(tools/ops의 boards, store, paths).
"""
import io
import json
import shlex
import subprocess
import tarfile

import paths
from boards import FIND_BENCH, NO_WINDOW, SshBoard
from errors import BoardError  # noqa: F401  app.py가 여기서 가져간다
from store import load_address, save_address  # noqa: F401  app.py가 여기서 가져간다

BENCH = paths.CODE / "tools" / "bench"
TEAM_RESULTS = BENCH / "results"  # 저장소에 커밋된 팀의 측정 기록. 읽기만 한다

MODEL = "yolo26n.onnx"  # Jetson에서 재는 모델. 라즈베리파이는 보드에 있는 것 중에서 고른다
POWER_MODES = ("25W", "MAXN_SUPER")  # 화면에 낼 것. 번호는 보드마다 달라서 바꿀 때 보드에서 읽는다
BUSY_BEFORE = 15  # 재기 전에 다른 프로그램이 CPU를 이만큼(%) 쓰고 있었으면 결과에 적는다. 평소에는 5% 안팎이다

STATUS_COMMAND = (
    "echo \"MODEL=$(cat /proc/device-tree/model 2>/dev/null | tr -d '\\0')\"; "
    "[ -e /etc/nv_tegra_release ] && echo JETSON=1; "
    "echo \"MODE=$(nvpmodel -q 2>/dev/null | head -1)\"; "
    "echo \"TEMP=$(cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null | sort -n | tail -1)\"; "
    f"pgrep {FIND_BENCH} >/dev/null && echo BUSY=1; true"
)
# 숨은 폴더(.vscode-server, .cache)는 보지 않는다
FIND_MODELS = "cd ~ && find . -maxdepth 4 -name '*.onnx' -size +100k -not -path '*/.*/*' 2>/dev/null"


def read_status(address):
    """보드가 무엇이고 지금 잴 수 있는지. mode는 Jetson에만 있다."""
    _, output, error = SshBoard(address).text(STATUS_COMMAND)
    found = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    if "MODEL" not in found:
        raise BoardError("보드의 상태를 읽지 못했습니다.\n" + error.strip()[-300:])
    return {
        "board": short_name(found["MODEL"]),
        "jetson": "JETSON" in found,
        "mode": found.get("MODE", "").split(":", 1)[-1].strip(),
        "temp_c": int(found["TEMP"]) / 1000 if found.get("TEMP", "").isdigit() else None,
        "busy": "BUSY" in found,
    }


def short_name(model):
    """표에 들어갈 길이로. Raspberry Pi 4 Model B Rev 1.5 → Raspberry Pi 4"""
    if not model:
        return "Linux 보드"
    if "Jetson" in model or "Orin" in model:
        return "Jetson"
    return model.split(" Model ")[0]


def find_models(address):
    """보드에 있는 ONNX 모델의 위치(홈 폴더 기준). ~/models에 있는 것이 앞에 온다."""
    names = [line.removeprefix("./") for line in SshBoard(address).text(FIND_MODELS, timeout=60)[1].splitlines()]
    return sorted(names, key=lambda name: (not name.startswith("models/"), name))


def change_power_mode(address, mode, password):
    SshBoard(address).change_power_mode(mode, password)


def run_bench(address, jetson, model, fps, cpu_load, seconds):
    """끝날 때까지 기다린다. 결과 파일은 데이터 폴더에 생긴다."""
    paths.results().mkdir(parents=True, exist_ok=True)
    (run_on_jetson if jetson else run_on_cpu)(address, model, fps, cpu_load, seconds)


def run_on_jetson(address, model, fps, cpu_load, seconds):
    """bench.ps1을 그대로 실행한다. 명령으로 잰 것과 같은 결과가 나온다."""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BENCH / "bench.ps1"),
         "-Board", address, "-Model", model, "-Fps", str(fps), "-CpuLoad", str(cpu_load), "-Seconds", str(seconds),
         "-Out", str(paths.results())],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )
    if result.returncode != 0:
        raise BoardError(result.stdout.strip()[-800:] or "측정에 실패했습니다.")


def pack_scripts():
    """보드로 보낼 측정 코드. bench.py가 board_check를 찾는 폴더 모양을 지킨다."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for file in (BENCH / "bench.py", BENCH / "bench_cpu.py", paths.CODE / "tools" / "board_check" / "board_check.py"):
            archive.add(file, f"{file.parent.name}/{file.name}")
    return packed.getvalue()


def run_on_cpu(address, model, fps, cpu_load, seconds):
    """코드를 보드의 임시 폴더에 풀어 돌리고 지운다. 결과는 출력으로 받아 보드에 아무것도 남기지 않는다."""
    # 파일 이름 뒤의 따옴표 때문에 이 셸은 FIND_BENCH에 걸리지 않는다. 걸리면 멈추기가 정리할 셸까지 끈다
    command = ("d=$(mktemp -d) || exit 1; trap 'rm -rf \"$d\"' EXIT; tar -xz -C \"$d\" && python3 \"$d/bench/bench_cpu.py\" "
               + shlex.join(["run", model, "--fps", str(fps), "--cpu-load", str(cpu_load), "--seconds", str(seconds)]))
    code, output, error = SshBoard(address).text(command, pack_scripts(), timeout=seconds + 120)
    if code != 0:
        raise BoardError(error.strip()[-800:] or "측정에 실패했습니다.")
    try:
        result = json.loads(output.splitlines()[-1])
        name = f"{result['measured_at'][:19].replace(':', '')}_{result['model']}_{result['precision']}_cpu.json"
    except (IndexError, ValueError, KeyError, TypeError):
        raise BoardError("측정 결과를 읽지 못했습니다.\n" + (error or output).strip()[-500:]) from None
    (paths.results() / name).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def stop_bench(address):
    SshBoard(address).ssh(f"pkill -TERM {FIND_BENCH}")


def result_files():
    """내가 잰 것(데이터 폴더)과 팀 기록(저장소). 같은 이름이면 내 것. 새것이 앞에 온다."""
    found = {}
    for folder in (TEAM_RESULTS, paths.results()):
        if folder.is_dir():
            found.update({path.name: path for path in folder.glob("*.json")})
    return [found[name] for name in sorted(found, reverse=True)]


def load_results():
    """새 결과가 앞에 온다. 읽을 수 없는 파일은 건너뛴다."""
    results = []
    for path in result_files():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            results.append({"file": path.name, "timeline": [fill(row) for row in data["measured"].get("timeline", [])], **summarize(data)})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return results


NOT_MEASURED = "안 잼"


def fill(row):
    """클럭은 Jetson이면 GPU, 라즈베리파이면 CPU의 것이다. 없는 값은 빈칸이 아니라 '안 잼'."""
    return {"power_w_mean": NOT_MEASURED, "clock": row.get("gpu_mhz_mean", row.get("cpu_mhz_mean", NOT_MEASURED)), **row}


def why_slowed(measured):
    """보드가 스스로 속도를 낮춘 이유. Jetson은 과전류 횟수, 라즈베리파이는 발열과 전압 부족을 센다."""
    if measured.get("slowed_by") is not None:
        return ", ".join(measured["slowed_by"]) or "없음"
    count = measured.get("overcurrent_events")
    return NOT_MEASURED if count is None else f"과전류 {count}회" if count else "없음"


def summarize(data):
    """결과 JSON을 화면과 공유 페이지에 쓸 글자로 바꾼다. 없는 값은 0이 아니라 '안 잼'."""
    measured, board = data["measured"], data["board"]

    def text(key, form="{:.2f}"):
        value = measured.get(key)
        return NOT_MEASURED if value is None else form.format(value)

    fps, cpu, before = data.get("target_fps"), data.get("cpu_load_cores") or 0, measured.get("cpu_pct_idle") or 0
    size = "x".join((measured.get("input") or "").split("x")[-2:])  # 1x3x320x320에서 그림 크기만. 이름이 같아도 크기가 다르면 다른 모델이다
    cpu_only = "cpu_mhz_mean" in measured
    setting = (f"{fps:g} FPS" if fps else "최대 속도") + (f" + CPU {cpu}코어" if cpu else "")
    seconds = data["seconds"]
    return {
        "date": data["measured_at"][:16].replace("T", " "),
        "board": short_name(board.get("모델")) if cpu_only else "Jetson",
        "mode": board.get("전원 모드") or "-",
        "condition": setting + (f" (다른 일 {before}%)" if before >= BUSY_BEFORE else ""),
        "model": f"{data['model']} {data['precision'].upper()} {size}".strip(),
        "seconds": f"{seconds}초",
        "mean": text("mean_ms"), "p99": text("p99_ms"), "max": text("max_ms"),
        "fps": text("throughput_fps", "{:.1f}" if cpu_only else "{:.0f}"), "skipped": text("skipped_frames", "{}"),
        "clock": text("cpu_mhz_mean" if cpu_only else "gpu_mhz_mean", "{}"), "power": text("power_w_mean", "{:.1f}"),
        "temp": f"{measured['temp_c_start']:.0f} → {measured['temp_c_max']:.0f}",
        "slowed": why_slowed(measured),
        "busy_before": before if before >= BUSY_BEFORE else 0,
        # 아래는 붙여 넣을 글(summary.py)에 쓴다
        "setting": setting, "paced": bool(fps), "chip": "CPU" if cpu_only else "GPU",
        "seconds_number": seconds, "length": f"{seconds // 60}분" if seconds % 60 == 0 else f"{seconds}초",
    }
