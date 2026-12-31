"""노트북에서만 열리는 화면. 일은 모두 ops.Ops가 하고, 여기서는 주고받기만 한다.

프로그램 하나, 주소 하나(127.0.0.1:8091)다. 첫 화면, 예시, 내 보드는 세션(session.Session)을 바꿔서 넘어간다.
프로그램을 다시 켜는 것은 업데이트로 코드가 바뀌었을 때뿐이다(docs/ARCHITECTURE.md).

화면을 모두 닫으면 이 프로그램도 꺼진다. 브라우저 프로세스가 끝나는 것으로는 알 수 없다. 이미 켜진 Edge가
창만 넘겨받고 새 프로세스는 바로 끝나기 때문이다. 그래서 화면이 이어 두는 연결(/api/open)을 센다.
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import repo
from boards import NO_WINDOW, terminal_name
from connect import Connector
from errors import BoardError, Unreachable
from ops import summarize
from repo import REPO
from session import DEMO, SETUP

UI = Path(__file__).with_name("ui")
ICON = Path(__file__).with_name("jetson-ops.ico")
LAB = REPO / "tools/bench_app/app.py"  # 측정 화면을 여기로 옮기기 전까지 버튼으로 연다
NAME = "jetson-ops"
TITLE = "EdgeDeck"  # ui/index.html의 제목과 같아야 열린 창을 찾는다
FIRST_OPEN_SECONDS = 60  # 처음 화면이 열릴 때까지 기다리는 시간
MAX_BODY = 1024 * 1024
FAQ = REPO / "docs/FAQ.md"
RESTARTED = "JETSON_OPS_RESTARTED"  # 업데이트하고 다시 켜졌다. 값은 그때의 세션(예시였으면 예시로 돌아온다). 열린 창이 다시 이어진다
CLOSE_SECONDS = 5  # 새로 고침도 잠깐 끊긴다. 이만큼 기다려 보고 끈다
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
ACTIONS = ("deploy", "rollback", "start", "stop")


class PatientBind:
    """포트를 열다 WinError 10014(잘못된 주소)가 나면 잠깐 쉬고 새 소켓으로 다시 연다.

    어떤 PC에서는 소켓을 연달아 열면 이 오류가 대부분의 시도에서 난다. 원인은 모른다(TROUBLESHOOTING 2026-12-16).
    2026-12-18 이 노트북에서 잰 값: 쉬지 않고 다시 열면 100번 중 77번은 100번 시도해도 못 열었고,
    0.2초 쉬고 다시 열면 100번 모두 3번 안에 열렸다. 넉넉히 10초까지 기다린다.
    """
    RETRY_SECONDS = 0.2
    TRIES = 50

    def __init__(self, *args, **kwargs):
        for tried in range(1, self.TRIES + 1):
            try:
                return super().__init__(*args, **kwargs)  # 실패하면 소켓은 스스로 닫는다
            except OSError as error:
                if getattr(error, "winerror", None) != 10014 or tried == self.TRIES:
                    raise
                time.sleep(self.RETRY_SECONDS)


class Server(PatientBind, ThreadingHTTPServer):
    allow_reuse_address = False  # 윈도우에서는 켜 두면 두 프로그램이 같은 포트를 열 수 있다

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # 답하는 중에 창을 닫은 것은 오류가 아니다
            super().handle_error(request, client_address)


class NotNow(BoardError):
    """보드에 묻기 전에 거절한다. 화면은 flag를 보고 무엇을 보여 줄지 정한다."""
    status, flag = 409, ""


class NoBoard(NotNow):
    """첫 화면에서는 보드가 없다. 화면은 첫 화면을 보여 준다."""
    flag = "setup"


class Paused(NotNow):
    """사용자가 연결을 해제한 보드다. 화면은 '다시 연결'을 보여 준다."""
    flag = "paused"


class OtherBoard(NotNow):
    """다른 창에서 보드를 바꿨다. 보고 있지 않은 보드를 멈추거나 바꾸지 않는다.

    409는 화면이 "다른 작업이 진행 중"으로 알고 이유를 보여 주지 않아서 412로 답한다.
    """
    status, flag = 412, "moved"


class OpenPages:
    """열려 있는 화면 수를 센다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._count = 0
        self._close_at = time.monotonic() + FIRST_OPEN_SECONDS

    def __enter__(self):
        with self._lock:
            self._count += 1

    def __exit__(self, *_):
        with self._lock:
            self._count -= 1
            self._close_at = time.monotonic() + CLOSE_SECONDS

    def all_closed(self):
        with self._lock:
            return self._count == 0 and time.monotonic() >= self._close_at


class Job:
    """한 번에 하나만 돌린다. 화면은 진행 상황을 물어보기만 한다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._state = {"running": False, "steps": [], "ok": None, "message": ""}

    def read(self):
        with self._lock:
            return {**self._state, "steps": list(self._state["steps"])}

    def clear(self):
        """세션을 바꿀 때 옛 보드의 끝난 작업 결과를 지운다."""
        with self._lock:
            if not self._state["running"]:
                self._state = {"running": False, "steps": [], "ok": None, "message": ""}

    def start(self, work):
        """work(say)를 따로 돌린다. say(문장)로 진행을 알리고 결과 기록을 돌려주는 함수다."""
        with self._lock:
            if self._state["running"]:
                return False
            self._state = {"running": True, "steps": [], "ok": None, "message": ""}
        threading.Thread(target=self._run, args=(work,), daemon=True).start()
        return True

    def _say(self, text):
        with self._lock:
            self._state["steps"].append(text)

    def _run(self, work):
        try:
            entry = work(self._say)
            ok, message = entry["ok"], summarize(entry)
        except BoardError as error:
            ok, message = False, str(error)
        except Exception as error:  # 예상 못 한 오류여도 화면이 "진행 중"에 멈춰 있지 않게 한다
            ok, message = False, f"{type(error).__name__}: {error}"
        with self._lock:
            self._state.update(running=False, ok=ok, message=message)


def read_faq():
    """"## 질문" 아래를 답으로 읽는다."""
    parts = FAQ.read_text(encoding="utf-8").split("\n## ")[1:]
    return [{"question": question.strip(), "answer": answer.strip()} for question, _, answer in (part.partition("\n") for part in parts)]


def make_handler(session, port, job, pages, restart, connector):
    # 시작할 때 있는 파일만 내준다. 주소를 경로로 쓰지 않아서 ui 폴더 밖은 열 수 없다
    files = {"/" + file.relative_to(UI).as_posix(): file for file in UI.rglob("*") if file.suffix in CONTENT_TYPES}
    files["/"] = files["/index.html"]
    started_at = time.time_ns()  # 업데이트한 화면이 예전 프로그램과 새 프로그램을 구분한다
    allowed_hosts = (f"127.0.0.1:{port}", f"localhost:{port}")

    def board_ops(headers, required=True):
        """지금 보드의 Ops. 보드에 접속하는 요청은 모두 여기를 지난다.

        X-Board는 그 창이 보고 있는 보드의 주소다. required가 아니면(읽기) 없어도 된다. 기록 내려받기 링크는 머리글을 붙일 수 없다.
        """
        seen = session.snapshot()
        _, ops, address = seen
        if ops is None:
            raise NoBoard("아직 보드를 고르지 않았습니다.")
        wanted = headers.get("X-Board")
        if wanted is None and required or wanted is not None and unquote(wanted) != address:
            raise OtherBoard("다른 창에서 보드를 바꿔서 실행하지 않았습니다. 지금 보드를 확인하고 다시 누르세요.")
        if session.is_paused(seen):
            raise Paused("연결을 해제한 보드입니다. '다시 연결'을 누르면 접속합니다.")
        return ops

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") not in allowed_hosts:
                return self.reply(403, {"error": "허용하지 않은 주소"})
            if self.path in files:
                file = files[self.path]
                return self.reply(200, file.read_bytes(), CONTENT_TYPES[file.suffix])
            if self.path == "/icon.ico":
                return self.reply(200, ICON.read_bytes(), "image/x-icon")
            if self.path == "/api/name":
                return self.reply(200, {"name": NAME, "started": started_at})
            if self.path == "/api/open":
                return self.stay_connected()
            if self.path == "/api/session":
                return self.reply(200, session.describe())
            if self.path == "/api/boards":
                return self.reply(200, {"mode": session.current()[0], "boards": session.overview()})
            if self.path == "/api/help":
                return self.reply(200, {"faq": read_faq(), "version": repo.app_version()["text"], "home": repo.HOME})
            if self.path == "/api/settings":
                return self.reply(200, {"app": repo.app_version(), **session.describe(), "terminal": terminal_name()})
            if self.path == "/api/update":
                return self.reply(200, repo.find_update())
            if self.path == "/api/connect":
                return self.reply(200, connector.read())
            if self.path == "/api/job":
                return self.reply(200, job.read())
            try:
                if self.path == "/api/state":
                    return self.reply(200, board_ops(self.headers, required=False).read_state())
                if self.path == "/api/board":
                    return self.reply(200, board_ops(self.headers, required=False).read_board())
                if self.path.startswith("/api/ask/"):
                    return self.reply(200, board_ops(self.headers, required=False).prepare_question(self.path.removeprefix("/api/ask/")))
                if self.path.startswith("/api/run/"):
                    return self.reply(200, {"report": board_ops(self.headers, required=False).read_run(self.path.removeprefix("/api/run/"))})
                if self.path.startswith("/api/log/"):
                    run = self.path.removeprefix("/api/log/")
                    return self.reply(200, board_ops(self.headers, required=False).read_log(run), "application/gzip", f"{run}.jsonl.gz")
            except NotNow as error:
                return self.reply(error.status, {"error": str(error), error.flag: True})
            except BoardError as error:
                missing = self.path.startswith("/api/log/")
                return self.reply(503 if isinstance(error, Unreachable) else 404 if missing else 502, {"error": str(error)})
            except ConnectionError:  # 답하는 사이에 화면을 새로 고치거나 닫았다. Server.handle_error가 조용히 넘긴다
                raise
            except Exception as error:  # 답하지 않고 끊으면 화면은 앱이 꺼진 줄 안다
                traceback.print_exc()
                return self.reply(500, {"error": f"보드의 답을 처리하지 못했습니다. {type(error).__name__}: {error}"})
            self.reply(404, {"error": "없는 주소"})

        def do_POST(self):
            # 다른 웹사이트가 이 화면 몰래 배포를 누르지 못하게 한다. 다른 사이트는 X-Ops 머리글을 붙여 보낼 수 없다
            if self.headers.get("Host") not in allowed_hosts or self.headers.get("X-Ops") != "1":
                return self.reply(403, {"error": "허용하지 않은 요청"})
            if self.path == "/api/update":
                return self.update()
            if self.path == "/api/session":
                return self.change_session()
            if self.path == "/api/connect":
                return self.connect_board()
            if self.path == "/api/boards/remove":
                return self.remove_board()
            if self.path == "/api/boards/connection":
                return self.change_connection()
            if self.path == "/api/boards/source":
                return self.change_source()
            if self.path == "/api/source/fetch":
                return self.fetch_source()
            if self.path == "/api/camera":
                return self.check_camera()
            if self.path == "/api/delete-run":
                return self.delete_run()
            action = self.path.removeprefix("/api/do/")
            if (action in ACTIONS or self.path == "/api/mode") and self.refuse_while_busy():
                return
            try:
                ops = board_ops(self.headers)
                if self.path == "/api/open-lab":  # 실험실은 저장된 보드를 잰다. 다른 창에서 바꿨으면 열지 않는다
                    subprocess.Popen([sys.executable, str(LAB)], cwd=LAB.parent, creationflags=NO_WINDOW)
                    return self.reply(202, {"error": ""})
                if self.path == "/api/terminal":
                    ops.open_terminal()
                    return self.reply(202, {"error": ""})
                if self.path == "/api/editor":
                    ops.open_editor()
                    return self.reply(202, {"error": ""})
                if self.path == "/api/ask":
                    ops.ask_in_terminal(*self.read_body("tool", "run", "text"))
                    return self.reply(202, {"error": ""})
                if self.path == "/api/mode":
                    mode, password = self.read_body("mode", "password")
                seen, seen_source = self.read_body("commit", "source", optional=("commit", "source")) if action == "deploy" else (None, None)
            except NotNow as error:
                return self.reply(error.status, {"error": str(error), error.flag: True})
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            except OSError as error:
                return self.reply(500, {"error": f"{ {'/api/editor': 'VS Code를', '/api/open-lab': '실험실을'}.get(self.path, '터미널을') } 열지 못했습니다: {error}"})
            if self.path == "/api/mode":
                work = lambda say: ops.change_mode(mode, password, say)
            elif action in ACTIONS:
                work = lambda say: ops.act(action, say, seen or None, seen_source or None)
            else:
                return self.reply(404, {"error": "없는 동작"})
            started = job.start(work)
            self.reply(202 if started else 409, {"error": "" if started else "다른 작업이 진행 중입니다."})

        def refuse_while_busy(self):
            """보드를 바꾸는 일은 한 번에 하나만 한다. 막았으면 True.

            화면은 409를 받으면 진행 중인 Job을 따라간다. 연결은 Job이 아니므로 423으로 답해 이유를 그대로 보여 주게 한다.
            """
            if job.read()["running"]:
                self.reply(409, {"error": "보드 작업이 끝난 뒤에 할 수 있습니다."})
            elif connector.read()["running"]:
                self.reply(423, {"error": "보드를 연결하고 있습니다. 열려 있는 창을 마치거나 닫은 뒤에 다시 하세요."})
            else:
                return False
            return True

        def change_session(self):
            """첫 화면, 예시, 내 보드 사이를 옮긴다. 프로그램은 그대로 돈다."""
            if self.refuse_while_busy():
                return
            try:
                wanted, address = self.read_body("mode", "address", optional=("address",))
                if wanted == SETUP:
                    session.use_setup()
                elif wanted == DEMO:
                    session.use_demo(address=address or None)
                elif wanted == "board":
                    session.use_board(address)
                else:
                    raise BoardError("없는 화면입니다.")
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            job.clear()  # 옛 보드의 끝난 작업 결과가 새 보드 새로고침 때 뜨지 않게 지운다
            self.reply(200, session.describe())

        def connect_board(self):
            """시작만 한다. 보드는 연결에 성공하면 Connector가 목록에 넣는다."""
            if self.refuse_while_busy():
                return
            try:
                connector.start(*self.read_body("address", "label", optional=("label",)))
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            self.reply(202, {"error": ""})

        def remove_board(self):
            if self.refuse_while_busy():
                return
            try:
                address = self.read_body("address")[0]
                before = session.active_key()
                described = session.remove_board(address)
                if before == address:
                    job.clear()
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            self.reply(200, described)

        def change_connection(self):
            if self.refuse_while_busy():
                return
            try:
                address, connected = self.read_body("address", "connected", optional=("connected",))
                self.reply(200, session.set_connected(address, connected.lower() in ("true", "1")))
            except BoardError as error:
                self.reply(400, {"error": str(error)})

        def _parse_source_request(self):
            """{'address', 'target'} 또는 {'address', 'source': {...}} 요청을 읽는다."""
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), MAX_BODY)))
                if not isinstance(body, dict) or "address" not in body:
                    raise ValueError
                address = str(body["address"])
                if "source" in body:
                    source = body["source"]
                    if not isinstance(source, dict):
                        raise ValueError
                    return address, source
                if "target" in body:
                    return address, {"kind": "builtin", "target": str(body["target"])}
                raise ValueError
            except (ValueError, KeyError, TypeError):
                raise BoardError("잘못된 요청입니다.") from None

        def _check_window_board(self):
            wanted = self.headers.get("X-Board")
            if wanted is not None and unquote(wanted) != session.active_key():
                raise OtherBoard("다른 창에서 보드를 바꿔서 실행하지 않았습니다. 지금 보드를 확인하고 다시 누르세요.")

        def change_source(self):
            if self.refuse_while_busy():
                return
            try:
                address, source = self._parse_source_request()
                self._check_window_board()
                clean, new_source = session.prepare_source(address, source)
                # 외부 저장소를 처음 받는 동안 배포나 보드 전환이 시작됐을 수 있으므로 저장 직전에 다시 확인한다
                if self.refuse_while_busy():
                    return
                self._check_window_board()
                self.reply(200, session.apply_source(address, clean, new_source))
            except NotNow as error:
                return self.reply(error.status, {"error": str(error), error.flag: True})
            except BoardError as error:
                return self.reply(400, {"error": str(error)})

        def fetch_source(self):
            try:
                self.reply(200, board_ops(self.headers).refresh_source())
            except NotNow as error:
                self.reply(error.status, {"error": str(error), error.flag: True})
            except BoardError as error:
                self.reply(400, {"error": str(error)})

        def check_camera(self):
            try:
                self.reply(200, board_ops(self.headers).check_camera())
            except NotNow as error:
                self.reply(error.status, {"error": str(error), error.flag: True})
            except BoardError as error:
                self.reply(503 if isinstance(error, Unreachable) else 502, {"error": str(error)})

        def update(self):
            if self.refuse_while_busy():
                return
            try:
                repo.update()
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            self.reply(202, {"error": ""})
            restart()

        def delete_run(self):
            if self.refuse_while_busy():
                return
            try:
                run_id = self.read_body("run")[0]
                result = board_ops(self.headers).delete_run(run_id)
            except NotNow as error:
                return self.reply(error.status, {"error": str(error), error.flag: True})
            except Unreachable as error:
                return self.reply(503, {"error": str(error)})
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            self.reply(200, result)

        def read_body(self, *names, optional=()):
            """받은 JSON에서 글자 값만 차례로 꺼낸다. optional에 든 이름은 없으면 빈 글자."""
            try:
                wanted = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), MAX_BODY)))
                return [str(wanted.get(name, "")) if name in optional else str(wanted[name]) for name in names]
            except (ValueError, KeyError, TypeError):
                raise BoardError("잘못된 요청입니다.") from None

        def stay_connected(self):
            """화면이 닫힐 때까지 연결을 잡고 있는다. 1초마다 보내 봐야 끊긴 것을 안다."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with pages:
                try:
                    while True:
                        self.wfile.write(b": open\n\n")
                        time.sleep(1)
                except OSError:
                    pass

        def reply(self, status, body, content_type="application/json; charset=utf-8", download=None):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="{download}"')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def open_window(url):
    """Edge가 있으면 주소창과 탭이 없는 앱 창으로, 없으면 기본 브라우저로 연다."""
    try:
        import winreg

        edge = winreg.QueryValue(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe")
        subprocess.Popen([edge, f"--app={url}"])
    except (ImportError, OSError):
        webbrowser.open(url)


def bring_to_front():
    """이미 열린 앱 창을 앞으로 가져온다. 없으면 False."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    window = user32.FindWindowW(None, TITLE)
    if not window:
        return False
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # SW_RESTORE: 최소화된 창을 되돌린다
    user32.SetForegroundWindow(window)
    return True


def is_already_open(url):
    try:
        with urllib.request.urlopen(f"{url}/api/name", timeout=2) as response:
            return json.load(response).get("name") == NAME
    except (OSError, ValueError, AttributeError):
        return False


def serve(session, port, show=open_window):
    """화면을 열고, 화면이 모두 닫힐 때까지 돈다. 하던 배포나 연결이 있으면 마치고 끝난다."""
    url = f"http://127.0.0.1:{port}"
    if is_already_open(url):
        if not bring_to_front():
            show(url)
        return
    job, pages, updated, connector = Job(), OpenPages(), threading.Event(), Connector(session)
    try:
        server = Server(("127.0.0.1", port), make_handler(session, port, job, pages, updated.set, connector))
    except OSError as error:
        if getattr(error, "winerror", None) == 10048:
            raise BoardError(f"다른 프로그램이 포트 {port}을(를) 쓰고 있어 열 수 없습니다. 그 프로그램을 닫고 다시 열어 주세요.") from None
        raise BoardError(f"이 PC에서 화면을 열 포트를 열지 못했습니다. 잠시 뒤 다시 열어 주세요. 계속되면 PC를 다시 시작해 주세요.\n{error}") from None

    def close_when_unused():
        while not updated.is_set() and not pages.all_closed() or job.read()["running"] or connector.read()["running"]:
            time.sleep(1)
        server.shutdown()

    threading.Thread(target=close_when_unused, daemon=True).start()
    restarted = os.environ.pop(RESTARTED, None)
    if restarted == DEMO and session.current()[0] == SETUP:
        session.use_demo()  # 예시를 보다 업데이트했으면 예시로 돌아온다
    if restarted is None:
        show(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    if updated.is_set():  # 새로 받은 코드는 새 프로그램으로 켜야 쓰인다. 포트를 놓은 뒤라야 겹치지 않는다
        subprocess.Popen([sys.executable, *sys.argv], env={**os.environ, RESTARTED: session.current()[0]}, creationflags=NO_WINDOW)
