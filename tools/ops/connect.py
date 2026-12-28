"""보드를 처음 연결한다: SSH 키 등록, 접속이 끊겨도 돌기, 재부팅해도 로그 남기기.

Board가 생기기 전의 일이라 Board 인터페이스에 넣지 않는다.
비밀번호는 앱이 받지 않는다. 새 창(connect_window.py)에서 ssh와 sudo가 직접 받는다.

창을 열기 전에 비밀번호 없이 한 번 접속해 본다. 주소가 틀렸거나 꺼진 보드는 여기서 이유를 알리고 끝낸다.
창이 열린 동안에는 보드에 접속해 보지 않는다. 최근 SSH 서버는 인증 실패가 잦은 주소를 잠시 막는다.
"""
import base64
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import store
from boards import NEW_CONSOLE, explain_connection, run_ssh
from errors import BoardError
from session import DEMO

SETUP = Path(__file__).with_name("board_setup.sh")
WINDOW = Path(__file__).with_name("connect_window.py")
UNSUPPORTED = "지원하지 않는 보드입니다. systemd와 Python 3.8 이상이 있는 Linux가 필요합니다."
PARTIAL = ("보드는 등록했지만 준비가 덜 끝났습니다. 비밀번호가 맞는지, 이 계정이 sudo를 쓸 수 있는지 확인한 뒤 "
           "보드 환경에서 '준비 마치기'를 누르세요.")
CANCELLED = "창이 닫혀 연결을 취소했습니다. 다시 하려면 연결을 누르세요."
WAITING = "새로 열린 창에서 보드 비밀번호를 입력해 주세요. 창이 안 보이면 작업 표시줄을 확인하세요."


def script():
    """보드로 보낼 스크립트. 윈도우에서 받은 저장소는 줄 끝이 CRLF일 수 있고, 그러면 보드에서 깨진다."""
    return SETUP.read_bytes().replace(b"\r\n", b"\n")


def setup_command(key):
    """보드에서 실행할 명령 하나. 표준 입력은 sudo가 비밀번호를 받을 터미널이라 스크립트를 명령에 담아 보낸다."""
    packed = base64.b64encode(script()).decode()
    return "sh -c " + shlex.quote(
        f't=$(mktemp) && trap "rm -f $t" EXIT && trap "exit 129" HUP INT TERM && '  # 창을 닫아 끊겨도 임시 파일을 지운다
        f"echo {packed} | base64 -d > $t && sh $t setup {shlex.quote(key)}")


def probe(address):
    """비밀번호 없이 접속해 본다. state는 ready(할 일 없음), setup(키는 됨), key(키부터), failed."""
    try:
        result = run_ssh(address, "sh -s check", script())
    except BoardError as error:
        return {"state": "failed", "message": str(error), "host": "", "model": ""}
    error = result.stderr.decode("utf-8", "replace")
    facts = dict(line.split("=", 1) for line in result.stdout.decode("utf-8", "replace").splitlines() if "=" in line)
    found = {"message": "", "host": facts.get("host", ""), "model": facts.get("model", "")}
    if result.returncode in (0, 10):
        return {**found, "state": "ready" if result.returncode == 0 else "setup"}
    if result.returncode == 3:
        return {**found, "state": "failed", "message": UNSUPPORTED}
    if result.returncode == 255:
        new = "Host key verification failed" in error and "HAS CHANGED" not in error
        if new or "Permission denied (" in error:
            return {**found, "state": "key"}
        return {**found, "state": "failed", "message": explain_connection(error)}
    return {**found, "state": "failed", "message": "보드를 확인하지 못했습니다.\n" + error.strip()[-300:]}


def done_message(found):
    return " · ".join(filter(None, (found["host"], found["model"]))) + " 연결했습니다."


def open_window(address, result, has_key):
    """비밀번호를 받을 창을 연다. 앱은 pythonw로 돌지만 창에는 글자를 보여 줄 python.exe가 필요하다."""
    python = Path(sys.executable).with_name("python.exe")
    return subprocess.Popen([str(python if python.exists() else sys.executable), "-X", "utf8", str(WINDOW), address,
                             "--result", str(result), *(["--has-key"] if has_key else [])], creationflags=NEW_CONSOLE)


class Connector:
    """진행 중인 연결 하나. 화면은 read()로 물어보기만 한다. 보드는 성공한 뒤에 한 번만 저장한다."""

    def __init__(self, session, look=probe, show=open_window, wait=0.3):
        self._session, self._look, self._show, self._wait = session, look, show, wait
        self._lock = threading.Lock()
        self._state = {"running": False, "state": "idle", "address": "", "message": ""}

    def read(self):
        with self._lock:
            return dict(self._state)

    def _set(self, state, message, running=False):
        with self._lock:
            self._state.update(state=state, message=message, running=running)

    def start(self, address, label=""):
        address = address.strip()
        if not store.is_address(address):
            raise BoardError("주소는 '계정@주소' 형식으로 적어 주세요.")
        if self._session.current()[0] == DEMO:
            raise BoardError("예시 화면에서는 보드를 연결할 수 없습니다.")
        with self._lock:
            if self._state["running"]:
                raise BoardError("다른 보드를 연결하고 있습니다. 열려 있는 창을 먼저 마치거나 닫아 주세요.")
            self._state = {"running": True, "state": "checking", "address": address, "message": "보드에 접속해 보는 중입니다."}
        threading.Thread(target=self._run, args=(address, label.strip() or None), daemon=True).start()

    def _run(self, address, label):
        try:
            found = self._look(address)
            if found["state"] == "ready":
                result = {"state": "done", "message": done_message(found)}
            elif found["state"] == "failed":
                result = found
            else:
                self._set("waiting", WAITING, running=True)
                result = self._ask(address, has_key=found["state"] == "setup")
            if result["state"] in ("done", "partial"):
                self._session.add_board(address, label=label)  # label이 None이면 전에 붙인 이름을 지킨다
            self._set(result["state"], result["message"])
        except BoardError as error:
            self._set("failed", str(error))
        except Exception as error:  # 화면이 "연결하는 중"에 멈춰 있지 않게 한다
            self._set("failed", f"연결하지 못했습니다. {type(error).__name__}: {error}")

    def _ask(self, address, has_key):
        """창이 남긴 결과를 기다린다. 결과 없이 창이 끝났으면 사용자가 닫은 것이다."""
        with tempfile.TemporaryDirectory(prefix="edgedeck-", ignore_cleanup_errors=True) as folder:
            file = Path(folder) / "result.json"
            window = self._show(address, file, has_key)
            while True:
                closed = window.poll() is not None  # 먼저 본다. 결과를 쓰고 바로 끝난 창을 취소로 읽지 않는다
                if file.exists():
                    return json.loads(file.read_text(encoding="utf-8"))
                if closed:
                    return {"state": "failed", "message": CANCELLED}
                time.sleep(self._wait)


# --- 여기부터는 새 창(connect_window.py)에서 돈다 ---

def ensure_key(folder=None):
    """이 노트북의 공개키. 없으면 만든다. 이미 있는 키는 절대 덮어쓰지 않는다."""
    private = (folder or Path.home() / ".ssh") / "id_ed25519"
    public = private.with_name("id_ed25519.pub")
    if not private.exists():
        if public.exists():
            raise BoardError(f"{public}만 있고 짝이 되는 키가 없습니다. 이 파일을 다른 이름으로 옮긴 뒤 다시 연결하세요.")
        private.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(private)]).returncode != 0:
            raise BoardError("SSH 키를 만들지 못했습니다.")
    elif not public.exists():
        made = subprocess.run(["ssh-keygen", "-y", "-f", str(private)], stdout=subprocess.PIPE)
        if made.returncode != 0 or not made.stdout.strip():
            raise BoardError(f"{private}에서 공개키를 읽지 못했습니다.")
        public.write_bytes(made.stdout)
    return public.read_text(encoding="utf-8").strip()


def key_has_passphrase():
    private = Path.home() / ".ssh" / "id_ed25519"
    return subprocess.run(["ssh-keygen", "-y", "-P", "", "-f", str(private)], stdin=subprocess.DEVNULL, capture_output=True).returncode != 0


def ask_board(address, command):
    """사람이 비밀번호를 넣는 접속. 그래서 BatchMode를 넣지 않는다."""
    for _ in range(3):
        started = time.monotonic()
        code = subprocess.run(["ssh", "-t", "-o", "ConnectTimeout=8", address, command]).returncode
        # 어떤 노트북에서는 연결할 포트를 열지 못하고 바로 끝난다(boards.run_ssh). 사람이 답했다면 1초보다 오래 걸린다
        if code != 255 or time.monotonic() - started > 1:
            break
    return code


def set_up(address, has_key):
    """보드를 준비하고 비밀번호 없이 다시 접속되는지 확인한다. {"state": done | partial | failed, "message"}."""
    code = ask_board(address, setup_command("" if has_key else ensure_key()))
    failed = {3: UNSUPPORTED, 4: "보드의 ~/.ssh에 키를 쓰지 못했습니다. 저장 공간과 폴더 권한을 확인하세요.",
              255: "접속하지 못했습니다. 계정과 비밀번호를 확인하고 잠시 뒤 다시 연결하세요."}
    if code not in (0, 2):
        return {"state": "failed", "message": failed.get(code, f"보드를 준비하다 멈췄습니다(코드 {code}). 다시 연결하세요.")}
    found = probe(address)
    if found["state"] == "key":
        why = "이 노트북의 SSH 키에 암호가 걸려 있어 앱이 쓸 수 없습니다." if key_has_passphrase() \
            else "키를 등록했지만 보드가 받지 않습니다. 보드 홈 폴더의 권한이나 SSH 설정을 확인하세요."
        return {"state": "failed", "message": why}
    if found["state"] == "failed":
        return found
    if code == 2 or found["state"] == "setup":
        return {"state": "partial", "message": PARTIAL}
    return {"state": "done", "message": done_message(found)}


def write_result(file, result):
    """앱이 반쯤 쓴 파일을 읽지 않게 다 쓴 뒤 이름을 바꾼다."""
    temporary = file.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, file)
