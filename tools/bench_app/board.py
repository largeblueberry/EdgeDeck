"""보드와 주고받는 일만 한다. 화면 코드는 app.py에 있다."""
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent / "bench"
RESULTS = BENCH / "results"
CONFIG = HERE / "local.json"  # 보드 주소만 저장한다. 비밀번호는 어디에도 저장하지 않는다. Git에서 제외

MODEL = "yolo26n.onnx"
POWER_MODES = ("25W", "MAXN_SUPER")  # 화면에 낼 것. 번호는 보드마다 달라서 바꿀 때 보드에서 읽는다
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 검은 창이 뜨지 않게 한다
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]

# [b]처럼 쓰면 pgrep이 자기 자신을 찾지 않는다
FIND_BENCH = "-f '[b]ench.py models/'"
STATUS_COMMAND = (
    "nvpmodel -q | head -1; "
    "for z in /sys/class/thermal/thermal_zone*; do cat $z/temp 2>/dev/null || echo 0; done | paste -sd' '; "
    f"pgrep {FIND_BENCH} >/dev/null && echo BUSY || echo IDLE"
)


class BoardError(Exception):
    """화면에 그대로 보여 줄 수 있는 오류."""


def load_address():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))["board"]
    except (OSError, ValueError, KeyError):
        return ""


def save_address(address):
    # ssh 옵션으로 읽힐 수 있는 값(-로 시작)이나 공백을 막는다
    if not re.fullmatch(r"[\w.]+[\w.-]*(@[\w.][\w.-]*)?", address):
        raise BoardError("주소는 '계정@주소' 형식으로 적어 주세요.")
    CONFIG.write_text(json.dumps({"board": address}), encoding="utf-8")


def _ssh(address, command, stdin=None, timeout=30):
    try:
        return subprocess.run(
            ["ssh", *SSH_OPTIONS, address, command], input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise BoardError("보드가 응답하지 않습니다.") from None


def read_status(address):
    result = _ssh(address, STATUS_COMMAND)
    lines = result.stdout.splitlines()
    if result.returncode != 0 or len(lines) < 3:
        raise BoardError("보드에 연결할 수 없습니다. 전원과 네트워크를 확인하세요.\n" + result.stderr.strip()[-300:])
    return {
        "mode": lines[0].split(":", 1)[-1].strip(),
        "temp_c": max(int(value) for value in lines[1].split()) / 1000,
        "busy": lines[2] == "BUSY",
    }


def change_power_mode(address, mode, password):
    """비밀번호는 SSH로 암호화된 입력으로만 보낸다. 명령줄과 기록에 남지 않는다."""
    if read_status(address)["busy"]:
        raise BoardError("보드에서 측정이 돌고 있어 모드를 바꾸지 않았습니다.")
    found = dict(re.findall(r"^\s*<\s*POWER_MODEL\s+ID=(\d+)\s+NAME=(\w+)", _ssh(address, "cat /etc/nvpmodel.conf").stdout, re.M))
    number = next((number for number, name in found.items() if name == mode), None)
    if number is None:
        raise BoardError(f"이 보드에는 {mode} 모드가 없습니다. 있는 모드: {', '.join(found.values()) or '읽지 못함'}")
    result = _ssh(address, f"sudo -k -S -p '' nvpmodel -m {number}", stdin=password + "\n")
    now = read_status(address)["mode"]
    if now == mode:
        return
    detail = result.stdout + result.stderr
    if "incorrect password" in detail or "try again" in detail or "no password was provided" in detail:
        raise BoardError("비밀번호가 맞지 않습니다.")
    if "reboot" in detail.lower():
        raise BoardError("재부팅해야 바뀌는 상태입니다. 보드에서 직접 바꿔 주세요.")
    raise BoardError(f"바뀌지 않았습니다. 지금 모드는 {now}입니다.\n{detail.strip()[-300:]}")


def start_bench(address, fps, cpu_load, seconds):
    """bench.ps1을 그대로 실행한다. 명령으로 잰 것과 같은 결과가 나온다."""
    return subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BENCH / "bench.ps1"),
         "-Board", address, "-Model", MODEL, "-Fps", str(fps), "-CpuLoad", str(cpu_load), "-Seconds", str(seconds)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )


def stop_bench(address):
    _ssh(address, f"pkill -TERM {FIND_BENCH}")


def load_results():
    """새 결과가 앞에 온다. 읽을 수 없는 파일은 건너뛴다."""
    results = []
    for path in sorted(RESULTS.glob("*.json"), reverse=True):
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
