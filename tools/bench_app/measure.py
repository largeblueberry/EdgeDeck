"""실험실이 보드와 결과 파일로 하는 일. 화면 코드는 app.py에 있다.

보드 접속(SSH), 보드 주소, 데이터 폴더는 Jetson Ops와 같은 것을 쓴다(tools/ops의 boards, store, paths).
"""
import json
import subprocess

import paths
from boards import FIND_BENCH, NO_WINDOW, SshBoard
from errors import BoardError  # noqa: F401  app.py가 여기서 가져간다
from store import load_address, save_address  # noqa: F401  app.py가 여기서 가져간다

BENCH = paths.CODE / "tools" / "bench"
TEAM_RESULTS = BENCH / "results"  # 저장소에 커밋된 팀의 측정 기록. 읽기만 한다

MODEL = "yolo26n.onnx"
POWER_MODES = ("25W", "MAXN_SUPER")  # 화면에 낼 것. 번호는 보드마다 달라서 바꿀 때 보드에서 읽는다

STATUS_COMMAND = (
    "nvpmodel -q | head -1; "
    "for z in /sys/class/thermal/thermal_zone*; do cat $z/temp 2>/dev/null || echo 0; done | paste -sd' '; "
    f"pgrep {FIND_BENCH} >/dev/null && echo BUSY || echo IDLE"
)


def read_status(address):
    code, output, error = SshBoard(address).text(STATUS_COMMAND)
    lines = output.splitlines()
    if code != 0 or len(lines) < 3:
        raise BoardError("보드에 연결할 수 없습니다. 전원과 네트워크를 확인하세요.\n" + error.strip()[-300:])
    return {
        "mode": lines[0].split(":", 1)[-1].strip(),
        "temp_c": max(int(value) for value in lines[1].split()) / 1000,
        "busy": lines[2] == "BUSY",
    }


def change_power_mode(address, mode, password):
    SshBoard(address).change_power_mode(mode, password)


def start_bench(address, fps, cpu_load, seconds):
    """bench.ps1을 그대로 실행한다. 명령으로 잰 것과 같은 결과가 나온다. 결과는 데이터 폴더로 받는다."""
    paths.results().mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BENCH / "bench.ps1"),
         "-Board", address, "-Model", MODEL, "-Fps", str(fps), "-CpuLoad", str(cpu_load), "-Seconds", str(seconds),
         "-Out", str(paths.results())],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )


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
            results.append({"file": path.name, "timeline": data["measured"].get("timeline", []), **summarize(data)})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return results


def summarize(data):
    """결과 JSON을 화면과 공유 페이지에 쓸 글자로 바꾼다. 없는 값은 0이 아니라 '안 잼'."""
    measured = data["measured"]

    def text(key, form="{:.2f}"):
        value = measured.get(key)
        return "안 잼" if value is None else form.format(value)

    fps, cpu = data.get("target_fps"), data.get("cpu_load_cores") or 0
    return {
        "date": data["measured_at"][:16].replace("T", " "),
        "mode": data["board"]["전원 모드"],
        "condition": (f"{fps:g} FPS" if fps else "최대 속도") + (f" + CPU {cpu}코어" if cpu else ""),
        "model": f"{data['model']} {data['precision'].upper()}",
        "seconds": f"{data['seconds']}초",
        "mean": text("mean_ms"), "p99": text("p99_ms"), "max": text("max_ms"),
        "fps": text("throughput_fps", "{:.0f}"), "skipped": text("skipped_frames", "{}"),
        "clock": text("gpu_mhz_mean", "{}"), "power": text("power_w_mean", "{:.1f}"),
        "temp": f"{measured['temp_c_start']:.0f} → {measured['temp_c_max']:.0f}",
        "overcurrent": text("overcurrent_events", "{}"),
    }
