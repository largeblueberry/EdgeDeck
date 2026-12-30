"""보드와 주고받는 일. 사용하는 쪽(ops.Ops)은 Board 인터페이스만 안다.

SshBoard는 진짜 보드에 SSH로 접속한다. demo.DemoBoard는 지어낸 값으로 같은 인터페이스에 답한다.
보드에는 미리 설치할 것이 없다. 이 노트북의 스크립트를 보내 실행하고 JSON으로 결과를 받는다.
"""
import json
import re
import shlex
import shutil
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path

import editor
import paths
from errors import BoardError, Unreachable
from sources import is_release_id

BOARD_SIDE = Path(__file__).with_name("board_side.py")
BOARD_CHECK = paths.CODE / "tools" / "board_check" / "board_check.py"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 검은 창이 뜨지 않게 한다
NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
SSH_TRIES = 3
FIND_BENCH = r"-f '[b]ench\.py models/|[b]ench_cpu\.py run'"  # [b]처럼 쓰면 pgrep이 자기 자신을 찾지 않는다


class Board(ABC):
    """보드 하나. 무엇을 물을 수 있는지만 정한다. 어떻게 닿는지는 구현이 정한다."""

    demo = False  # 지어낸 보드인가. 화면이 "예시"라고 알린다
    name = ""     # 화면과 설정에 보이는 이름. 진짜 보드는 계정@주소

    @abstractmethod
    def call(self, command, *arguments, timeout=90):
        """보드에서 board_side.py의 명령을 실행하고 JSON 결과를 dict로 받는다. 보드가 오류를 답하면 BoardError."""

    @abstractmethod
    def check(self):
        """보드 환경 점검(board_check.py --json)의 결과."""

    @abstractmethod
    def check_camera(self):
        """카메라를 쓸 수 있는지, 연결돼 있으면 사진이 찍히는지(board_check.py --camera). 사진은 보드에 남기지 않는다."""

    @abstractmethod
    def send_release(self, commit, archive):
        """배포할 버전의 파일(tar)을 보드의 releases/<commit>에 둔다. 바꿔 끼우는 것은 call("deploy")가 한다."""

    @abstractmethod
    def read_log(self, run):
        """실행 하나의 기록 전체(gzip bytes)."""

    @abstractmethod
    def change_power_mode(self, mode, password):
        """전원 모드를 바꾼다. 비밀번호는 저장하지도 기록하지도 않는다."""

    @abstractmethod
    def open_terminal(self):
        """보드에 접속한 터미널을 새 창으로 연다."""

    @abstractmethod
    def open_editor(self):
        """보드의 홈 폴더를 노트북의 VS Code로 연다. 열 수 없으면 이유를 BoardError로."""


def explain_connection(error):
    """처음 쓰는 사람은 전원보다 접속 준비에서 막힌다. 고칠 곳이 다르므로 나눠서 말한다."""
    if "REMOTE HOST IDENTIFICATION HAS CHANGED" in error:  # 다른 보드일 수도 있어 앱이 스스로 지우지 않는다
        return "전에 이 주소로 접속한 보드와 다른 보드입니다. SD 카드를 다시 구웠거나 보드를 바꾼 것이 맞다면 터미널에서 'ssh-keygen -R 주소'(계정@ 없이)를 실행한 뒤 다시 연결하세요."
    if "Host key verification failed" in error:
        return "이 보드에 처음 접속합니다. 보드 현황의 '보드 추가'에서 이 주소로 연결을 누르세요."
    if "Permission denied (" in error:  # 괄호가 없으면 방화벽이 막은 것이다
        return "보드가 이 노트북을 모릅니다. 보드 현황의 '보드 추가'에서 이 주소로 연결을 누르세요."
    if "Connection refused" in error:
        return "보드는 켜져 있는데 SSH 접속을 받지 않습니다. 켜지는 중이면 잠시 기다리세요."
    if "Could not resolve hostname" in error:
        return "이 이름의 보드를 찾지 못했습니다. 오타가 없는지 보고, 이름 대신 IP 주소를 적어 보세요."
    if "Not allowed at this time" in error or "Connection closed by" in error or "Connection reset by" in error:
        return "보드가 접속을 끊었습니다. 비밀번호를 여러 번 틀리면 잠시 막습니다. 1분쯤 뒤에 다시 하세요."
    return "보드에 연결할 수 없습니다. 보드의 전원, 같은 네트워크인지, 주소가 맞는지 확인하세요."


def terminal_command(address, windows_terminal):
    """보드에 접속한 터미널을 새 창으로 여는 명령. 사람이 쓰는 창이라 BatchMode를 넣지 않는다. 처음 보는 보드면 물어볼 수 있어야 한다.

    주소는 저장할 때 형식을 검사했다(store.is_address). -로 시작하지 않아 ssh 옵션으로 읽히지 않는다.
    """
    if windows_terminal:
        return ["wt", "new-tab", "--title", "보드", "ssh", address]
    return ["cmd", "/k", "ssh", address]  # 접속이 끊겨도 창이 바로 닫히지 않아 이유를 읽을 수 있다


def terminal_name():
    return "Windows 터미널" if shutil.which("wt") else "명령 프롬프트"


def run_ssh(address, command, stdin=None, timeout=30):
    """비밀번호를 묻지 않는 접속으로 명령 하나를 실행한다. 답이 없으면 Unreachable."""
    for _ in range(SSH_TRIES):
        try:
            result = subprocess.run(["ssh", *SSH_OPTIONS, address, command], input=stdin,
                                    stdin=None if stdin is not None else subprocess.DEVNULL,
                                    capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise Unreachable("보드가 응답하지 않습니다.") from None
        # 노트북이 연결할 포트를 열지 못한 경우다. 보드에 닿기 전이라 다시 해도 같은 일을 두 번 하지 않는다
        if not (result.returncode == 255 and b"Bad address" in result.stderr):
            break
    return result


class SshBoard(Board):
    def __init__(self, address):
        self.address = self.name = address

    def ssh(self, command, stdin=None, timeout=30):
        """명령 하나를 실행한다. 보드에 닿지 못했으면 Unreachable, 닿았지만 들어가지 못했으면 BoardError."""
        result = run_ssh(self.address, command, stdin, timeout)
        if result.returncode == 255:
            error = result.stderr.decode("utf-8", "replace")
            answered = "Permission denied (" in error or "Host key verification failed" in error  # 보드에 닿았지만 들어가지 못했다
            raise (BoardError if answered else Unreachable)(explain_connection(error))
        return result

    def text(self, command, stdin=None, timeout=30):
        """명령의 출력(글자)과 오류 출력을 합쳐 (종료 코드, 출력, 오류)로."""
        result = self.ssh(command, stdin.encode() if isinstance(stdin, str) else stdin, timeout)
        return result.returncode, result.stdout.decode("utf-8", "replace"), result.stderr.decode("utf-8", "replace")

    def _script(self, script, arguments, timeout):
        result = self.ssh(shlex.join(["python3", "-", *arguments]), script.read_bytes(), timeout)
        try:
            data = json.loads(result.stdout)
        except ValueError:
            raise BoardError("보드에서 오류가 났습니다.\n" + result.stderr.decode("utf-8", "replace").strip()[-500:]) from None
        if "error" in data:
            raise BoardError(data["error"])
        return data

    def call(self, command, *arguments, timeout=90):
        return self._script(BOARD_SIDE, [command, *arguments], timeout)

    def check(self):
        return self._script(BOARD_CHECK, ["--json"], 60)

    def check_camera(self):
        return self._script(BOARD_CHECK, ["--camera"], 90)

    def send_release(self, commit, archive):
        if not is_release_id(commit):
            raise BoardError(f"배포 버전 이름이 올바르지 않습니다: {commit}")
        quoted = shlex.quote(commit)
        receive = (f"set -e; cd ~/robot/releases; new=$(mktemp -d .new-XXXXXX); trap 'rm -rf \"$new\"' EXIT; "
                   f"tar -x -C \"$new\"; printf '%s\\n' {quoted} > \"$new/RELEASE\"; mv -T \"$new\" {quoted}")
        result = self.ssh(receive, archive, timeout=60)
        if result.returncode != 0:
            raise BoardError("보내지 못했습니다. 돌던 버전은 그대로입니다.\n" + result.stderr.decode("utf-8", "replace").strip())

    def read_log(self, run):
        if not re.fullmatch(r"[0-9a-f-]+", run):
            raise BoardError("없는 실행 번호입니다.")
        result = self.ssh(f"nice -n 19 gzip -c ~/robot/logs/{run}/*.jsonl", None, timeout=120)
        if result.returncode != 0:
            raise BoardError("기록을 찾을 수 없습니다. 오래돼서 지워졌을 수 있습니다.")
        return result.stdout

    def power_mode(self):
        """지금 전원 모드의 이름과 측정이 도는 중인지."""
        _, output, _ = self.text(f"nvpmodel -q | head -1; pgrep {FIND_BENCH} >/dev/null && echo BUSY || echo IDLE")
        lines = output.splitlines()
        if len(lines) < 2:
            raise BoardError("전원 모드를 읽지 못했습니다.")
        return lines[0].split(":", 1)[-1].strip(), lines[1] == "BUSY"

    def change_power_mode(self, mode, password):
        """비밀번호는 SSH로 암호화된 입력으로만 보낸다. 명령줄과 기록에 남지 않는다."""
        if self.power_mode()[1]:
            raise BoardError("보드에서 측정이 돌고 있어 모드를 바꾸지 않았습니다.")
        found = dict(re.findall(r"^\s*<\s*POWER_MODEL\s+ID=(\d+)\s+NAME=(\w+)", self.text("cat /etc/nvpmodel.conf")[1], re.M))
        number = next((number for number, name in found.items() if name == mode), None)
        if number is None:
            raise BoardError(f"이 보드에는 {mode} 모드가 없습니다. 있는 모드: {', '.join(found.values()) or '읽지 못함'}")
        _, output, error = self.text(f"sudo -k -S -p '' nvpmodel -m {number}", stdin=password + "\n")
        now = self.power_mode()[0]
        if now == mode:
            return
        detail = output + error
        if "incorrect password" in detail or "try again" in detail or "no password was provided" in detail:
            raise BoardError("비밀번호가 맞지 않습니다.")
        if "reboot" in detail.lower():
            raise BoardError("재부팅해야 바뀌는 상태입니다. 보드에서 직접 바꿔 주세요.")
        raise BoardError(f"바뀌지 않았습니다. 지금 모드는 {now}입니다.\n{detail.strip()[-300:]}")

    def open_terminal(self):
        use_wt = bool(shutil.which("wt"))
        subprocess.Popen(terminal_command(self.address, use_wt), creationflags=0 if use_wt else NEW_CONSOLE)

    def open_editor(self):
        """배포한 코드(~/robot)가 아니라 홈을 연다. 배포본을 직접 고치면 배포 기록과 달라진다."""
        code = editor.require_editor()
        home = self.text("printf '%s' \"$HOME\"")[1]  # 꺼진 보드면 여기서 이유를 말한다. VS Code의 오류보다 알기 쉽다
        if not home.startswith("/"):
            raise BoardError("보드의 홈 폴더를 읽지 못했습니다.")
        editor.open_folder(code, self.address, home)
