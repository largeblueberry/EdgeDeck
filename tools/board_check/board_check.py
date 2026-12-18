#!/usr/bin/env python3
"""보드 상태 확인. 읽기만 하고 보드 설정은 바꾸지 않는다.

Jetson이 아니면(라즈베리파이 등) Jetson에만 있는 항목을 뺀다.

  python3 board_check.py           터미널에 출력 (모두 통과하면 종료 코드 0, 아니면 1)
  python3 board_check.py --json    JSON으로 출력 (측정 기록에 붙이는 용도)
  python3 board_check.py --serve   웹 화면 (Ctrl+C로 종료)

보드에 기본으로 있는 Python만 쓴다. 따로 설치할 것이 없다.
"""
import argparse
import functools
import importlib.util
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from pathlib import Path

# 우리 팀이 맞추기로 한 기준값. 다르다고 알리기만 하고 배포를 막지 않는다. 다른 팀은 여기만 고친다.
EXPECTED_L4T = "36.4.4"
EXPECTED_POWER_MODE = "MAXN_SUPER"
EXPECTED_TENSORRT = "10.3.0"
MIN_FREE_GB = 10 if Path("/etc/nv_tegra_release").exists() else 3  # 기록만 최대 2 GB를 쓴다. Jetson은 모델과 엔진도 둔다

# NVIDIA의 JetPack Archive에서 옮긴 짝 (2026-12-17). 보드에는 JetPack 번호가 따로 적혀 있지 않다
JETPACK_BY_L4T = {
    "35.2.1": "5.1", "35.3.1": "5.1.1", "35.4.1": "5.1.2", "35.5.0": "5.1.3", "35.6.0": "5.1.4", "35.6.1": "5.1.5",
    "35.6.2": "5.1.5", "35.6.4": "5.1.6", "35.6.5": "5.1.7", "35.7.0": "5.1.8",
    "36.2.0": "6.0 DP", "36.3.0": "6.0", "36.4.0": "6.1", "36.4.3": "6.2", "36.4.4": "6.2.1", "36.5.0": "6.2.2", "36.5.2": "6.2.3",
    "39.2.0": "7.2",
}

JTOP_SOCKET = "/run/jtop.sock"
TENSORRT = r"libnvinfer(\d+|-bin)"  # 시스템 패키지 이름. 뒤의 숫자는 버전마다 다르다


def run(*command, timeout=20):
    """명령을 실행하고 출력을 돌려준다. 실패하면 예외를 던진다."""
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f"종료 코드 {result.returncode}")
    return result.stdout.strip()


# --- 검사 항목: 각 함수는 (통과 여부, 보여 줄 값)을 돌려준다 ---

def check_l4t():
    text = Path("/etc/nv_tegra_release").read_text()
    match = re.search(r"R(\d+) \(release\), REVISION: ([\d.]+)", text)
    if not match:
        return False, "버전을 읽지 못함"
    version = f"{match.group(1)}.{match.group(2)}"
    return version == EXPECTED_L4T, version


def check_power_mode():
    match = re.search(r"NV Power Mode: (.+)", run("nvpmodel", "-q"))
    mode = match.group(1).strip() if match else "읽지 못함"
    return mode == EXPECTED_POWER_MODE, mode


def check_tensorrt():
    # 별도 프로세스로 확인한다. import가 죽어도 이 프로그램은 계속 돈다.
    version = run(sys.executable, "-c", "import tensorrt; print(tensorrt.__version__)", timeout=60).splitlines()[-1]
    installed = packages(TENSORRT)
    # pip 등으로 한쪽만 바뀌면 버전이 어긋난다
    if installed and not any((one + ".").startswith(version + ".") for one in installed.split(", ")):
        return False, f"Python은 {version}, 시스템은 {installed}"
    return True, version


def check_tensorrt_version():
    version = packages(TENSORRT) or python_package("tensorrt") or "없음"
    return (version + ".").startswith(EXPECTED_TENSORRT + "."), version


def check_vision_libs():
    code = "import cv2, numpy; print('OpenCV', cv2.__version__, '/ numpy', numpy.__version__)"
    return True, run(sys.executable, "-c", code, timeout=60).splitlines()[-1]


def check_trtexec():
    path = "/usr/src/tensorrt/bin/trtexec"
    found = os.access(path, os.X_OK)
    return found, path if found else "없음"


def check_cuda():
    path = "/usr/local/cuda/lib64/libcudart.so"
    found = os.path.exists(path)
    return found, path if found else "없음"


def check_time_sync():
    # 보드와 노트북의 로그를 시각으로 맞추려면 시계가 먼저 맞아야 한다.
    synced = run("timedatectl", "show", "-p", "NTPSynchronized", "--value") == "yes"
    return synced, "동기화됨" if synced else "동기화 안 됨"


def check_jtop():
    # 꺼져 있으면 종료 코드가 0이 아니므로 run() 대신 출력만 본다.
    result = subprocess.run(["systemctl", "is-active", "jtop"], capture_output=True, text=True, timeout=10)
    state = result.stdout.strip() or "알 수 없음"
    if state != "active":
        return False, state
    # 서비스가 켜져 있어도 jtop 그룹이 아니면 jtop을 열 수 없다.
    if not os.access(JTOP_SOCKET, os.R_OK | os.W_OK):
        return False, "active, 하지만 이 계정은 접근 권한이 없음"
    return True, state

def check_voltage():
    """라즈베리파이는 전압이 모자라면 느려지거나 꺼진다. 어댑터나 케이블이 약할 때 흔하다."""
    flags = int(run("vcgencmd", "get_throttled").split("=")[1], 16)
    if flags & 1:
        return False, "지금 전압이 부족함"
    if flags & 1 << 16:
        return False, "켠 뒤로 전압이 부족했던 적이 있음"
    return True, "부족했던 적 없음"


def check_disk():
    free_gb = shutil.disk_usage("/").free / 1024**3
    return free_gb >= MIN_FREE_GB, f"{free_gb:.1f} GB 남음"


# (이름, 함수, 실패했을 때 할 일)
JETSON_CHECKS = [
    ("L4T 버전", check_l4t, f"팀 기준은 {EXPECTED_L4T}. SD 카드 이미지 버전을 확인"),
    ("전원 모드", check_power_mode, f"팀 기준은 {EXPECTED_POWER_MODE}. 번호는 /etc/nvpmodel.conf에서 찾아 sudo nvpmodel -m 번호"),
    ("TensorRT (Python)", check_tensorrt, "sudo apt install -y python3-libnvinfer. 버전이 어긋났으면 pip로 설치한 tensorrt를 지운다"),
    ("TensorRT 버전", check_tensorrt_version, f"팀 기준은 {EXPECTED_TENSORRT}"),
    ("OpenCV / numpy", check_vision_libs, "sudo apt install -y python3-opencv python3-numpy"),
    ("trtexec", check_trtexec, "JetPack의 TensorRT 패키지를 확인"),
    ("CUDA 라이브러리", check_cuda, "JetPack의 CUDA 패키지를 확인"),
    ("jtop", check_jtop, "sudo jtop --install-service 실행 후 로그아웃했다가 다시 접속"),
]
COMMON_CHECKS = [
    ("시각 동기화", check_time_sync, "인터넷 연결 확인 후 sudo timedatectl set-ntp true"),
    ("저장 공간", check_disk, f"{MIN_FREE_GB} GB 이상 필요. sudo apt clean"),
]
PI_CHECKS = [("전원 전압", check_voltage, "5V 3A 어댑터와 굵은 케이블로 바꾼다. USB 장치가 많으면 전원이 따로 있는 허브를 쓴다")]


def is_jetson():
    return Path("/etc/nv_tegra_release").exists()


def select_checks():
    return (JETSON_CHECKS if is_jetson() else []) + (PI_CHECKS if shutil.which("vcgencmd") else []) + COMMON_CHECKS


# --- 참고 값: 통과/실패가 없다 ---

def read_memory():
    info = dict(re.findall(r"^(\w+):\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M))
    total, available = int(info["MemTotal"]), int(info["MemAvailable"])
    return f"{(total - available) / 1024**2:.1f} / {total / 1024**2:.1f} GB 사용"


def read_temperature():
    readings = []
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            readings.append((int((zone / "temp").read_text()) / 1000, (zone / "type").read_text().strip()))
        except (OSError, ValueError, TypeError):
            continue  # 꺼져 있는 센서는 읽기 오류를 낸다 (Jetson에서는 TypeError로도 나온다)
    if not readings:
        return "읽지 못함"
    celsius, name = max(readings)
    return f"{celsius:.1f} °C (가장 높은 센서: {name})"


INFOS = [("메모리", read_memory), ("온도", read_temperature)]


# --- 설치된 버전: 없으면 None. 컨테이너 안은 보지 않는다 ---

def first_line(*command):
    """명령의 첫 줄. 프로그램이 없거나 실패하면 None."""
    try:
        return run(*command).splitlines()[0].strip()
    except (OSError, RuntimeError, IndexError, subprocess.TimeoutExpired):
        return None


@functools.lru_cache(maxsize=None)
def installed_packages():
    """설치된 시스템 패키지 {이름: 버전}. 지웠지만 설정만 남은 것은 뺀다."""
    lines = run("dpkg-query", "-W", "-f=${db:Status-Status}\t${Package}\t${Version}\n").splitlines()
    return dict(line.split("\t")[1:] for line in lines if line.startswith("installed\t"))


def packages(pattern):
    """이름이 맞는 패키지의 버전. JetPack마다 이름 뒤의 숫자가 달라 모양으로 찾는다. 여러 버전이면 모두 적는다.

    뒤에 붙는 배포 표시는 뗀다. 예: 9.3.0.75-1 → 9.3.0.75
    """
    found = {re.split(r"[-+~]", version.split(":")[-1])[0] for name, version in installed_packages().items() if re.fullmatch(pattern, name)}
    return ", ".join(sorted(found)) or None


def python_package(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def opencv():
    # CUDA 없이 빌드한 OpenCV는 설치돼 있어도 GPU를 쓰지 못한다. 버전만 보면 알 수 없다
    if importlib.util.find_spec("cv2") is None:
        return None
    return first_line(sys.executable, "-c", "import cv2; "
                      "print(cv2.__version__, '(GPU 사용 가능)' if cv2.cuda.getCudaEnabledDeviceCount() else '(CPU만 사용)')"
                      ) or "설치됐지만 불러오지 못함"  # numpy 버전이 맞지 않을 때 흔하다


def cuda():
    """/usr/local/cuda가 가리키는 것. 여러 개를 깔아도 실제로 쓰이는 것은 이것이다."""
    try:
        return json.loads(Path("/usr/local/cuda/version.json").read_text())["cuda"]["version"]
    except (OSError, ValueError, KeyError):
        return packages(r"cuda-(toolkit|runtime)-\d+-\d+")


TTY = Path("/sys/class/tty")


def serial_devices():
    """USB로 연결된 직렬 장치. MCU 보드(Arduino, ESP32, STM32 등)가 대개 이렇게 보인다. 핀에 직접 이은 것은 보이지 않는다."""
    names = []
    for tty in (*TTY.glob("ttyUSB*"), *TTY.glob("ttyACM*")):
        try:
            folder = (tty / "device").resolve()
            product = next((parent / "product" for parent in (folder, *folder.parents) if (parent / "product").is_file()), None)
            names.append(product.read_text(encoding="utf-8", errors="replace").strip() if product else tty.name)
        except OSError:  # 읽는 사이에 뽑혔다
            pass
    return ", ".join(sorted(names)) or None  # 꽂는 순서에 따라 바뀌는 번호는 넣지 않는다


def board_model():
    try:
        model = Path("/proc/device-tree/model").read_text().strip("\0\n")
    except OSError:
        return platform.machine()
    return model.replace("NVIDIA ", "").replace("Engineering Reference Developer Kit ", "")


def read_versions():
    system = re.search(r'PRETTY_NAME="(.+)"', Path("/etc/os-release").read_text())
    docker = re.search(r"[\d.]+", first_line("docker", "--version") or "")
    ros = sorted(path.name.capitalize() for path in Path("/opt/ros").glob("*"))
    jetson, l4t = is_jetson(), check_l4t()[1] if is_jetson() else None
    groups = {
        "보드": {
            "모델": board_model(),
            **({"JetPack": JETPACK_BY_L4T.get(l4t, "표에 없는 버전"), "L4T": l4t} if jetson else {}),
            "운영체제": system and system.group(1), "커널": platform.release(), "USB 직렬 장치(MCU)": serial_devices(),
        },
        **({"GPU와 추론": {
            "CUDA": cuda(), "cuDNN": packages(r"libcudnn\d+(-cuda-\d+)?"),
            "TensorRT": packages(TENSORRT) or python_package("tensorrt"), "VPI": packages(r"libnvvpi\d+"),
        }} if jetson else {}),
        "Python": {
            "Python": platform.python_version(), "numpy": python_package("numpy"), "OpenCV": opencv(),
            "PyTorch": python_package("torch"),
            "ONNX Runtime": python_package("onnxruntime-gpu") or python_package("onnxruntime"),
        },
        "로봇과 컨테이너": {
            "ROS 2": ", ".join(ros) or None, "Docker": docker and docker.group(),
            **({"NVIDIA Container Toolkit": packages("nvidia-container-toolkit"), "jtop": python_package("jetson-stats")} if jetson else {}),
        },
    }
    return [{"group": group, "name": name, "value": value} for group, items in groups.items() for name, value in items.items()]


def collect():
    """모든 검사를 돌려 결과를 dict 하나로 모은다. 터미널·JSON·웹이 같은 결과를 쓴다."""
    checks = []
    for name, function, fix in select_checks():
        try:
            ok, value = function()
        except Exception as error:  # 하나가 실패해도 나머지 검사는 계속한다
            ok, value = False, f"확인 실패: {error}"
        checks.append({"name": name, "ok": ok, "value": value, "fix": "" if ok else fix})
    infos = []
    for name, function in INFOS:
        try:
            value = function()
        except Exception as error:
            value = f"확인 실패: {error}"
        infos.append({"name": name, "value": value})
    try:
        versions = read_versions()
    except Exception:  # 버전을 못 읽어도 점검 결과는 돌려준다
        versions = []
    return {
        "board": socket.gethostname(),
        "jetson": is_jetson(),
        "checked_at": datetime.now().astimezone().isoformat(timespec="milliseconds"),
        "ok": all(item["ok"] for item in checks),
        "checks": checks,
        "infos": infos,
        "versions": versions,
    }


def print_report(report):
    print(f"{report['board']}  {report['checked_at']}")
    for item in report["checks"]:
        print(f"  {'✔' if item['ok'] else '✘'} {item['name']}: {item['value']}")
        if item["fix"]:
            print(f"      → {item['fix']}")
    for item in report["infos"]:
        print(f"  · {item['name']}: {item['value']}")
    print("설치된 버전")
    for item in report["versions"]:
        print(f"  {item['name']}: {item['value'] or '없음'}")


# --- 웹 ---

_lock = threading.Lock()


def collect_one_at_a_time():
    """버튼을 연달아 눌러도 검사가 겹쳐 돌지 않게 한다."""
    with _lock:
        return collect()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            page = Path(__file__).with_name("index.html").read_bytes()
            self.reply(200, "text/html; charset=utf-8", page)
        elif self.path == "/api/check":
            body = json.dumps(collect_one_at_a_time(), ensure_ascii=False).encode()
            self.reply(200, "application/json; charset=utf-8", body)
        else:
            self.reply(404, "text/plain; charset=utf-8", b"not found")

    def reply(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # 요청마다 로그를 찍지 않는다


def serve(host, port):
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as error:
        print(f"Cannot open {host}:{port}: {error}", file=sys.stderr)
        return 1
    print(f"Serving on {host}:{port}. Press Ctrl+C to stop.", flush=True)  # Windows 창에서 안 깨지게 영어로
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main():
    parser = argparse.ArgumentParser(description="보드 상태 확인 (읽기 전용)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="JSON으로 출력")
    mode.add_argument("--serve", action="store_true", help="웹 화면을 띄운다")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--host", default="127.0.0.1",
                        help="기본은 보드 안에서만 접속 가능. 0.0.0.0이면 같은 네트워크의 누구나 볼 수 있다 (로그인 없음)")
    args = parser.parse_args()

    if args.serve:
        return serve(args.host, args.port)
    report = collect()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
