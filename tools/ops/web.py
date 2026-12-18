"""노트북에서만 열리는 화면. 일은 모두 ops.py의 함수가 하고, 여기서는 주고받기만 한다.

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
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import repo
from start import PatientBind
from ops import (NO_WINDOW, REPO, BoardError, Unreachable, act, ask_in_terminal, change_mode, open_board_terminal, prepare_question, read_board,
                 read_log, read_run, read_state, save_address, summarize, terminal_name)

UI = Path(__file__).with_name("ui")
ICON = Path(__file__).with_name("jetson-ops.ico")
LAB = REPO / "tools/bench_app/app.py"  # 측정 화면을 여기로 옮기기 전까지 버튼으로 연다
NAME = "jetson-ops"
START_NAME = "jetson-ops-start"  # 같은 포트에서 먼저 뜨는 첫 화면(start.py). 둘 다 이 앱이다
TITLE = "Jetson Ops"  # ui/index.html의 제목과 같아야 열린 창을 찾는다
FIRST_OPEN_SECONDS = 60  # 처음 화면이 열릴 때까지 기다리는 시간
MAX_BODY = 1024 * 1024
FAQ = REPO / "docs/FAQ.md"
FIRST_SCREEN = "JETSON_OPS_FIRST_SCREEN"  # 예시 화면에서 "첫 화면으로"를 눌렀다. launch.pyw가 첫 화면을 다시 연다
RESTARTED = "JETSON_OPS_RESTARTED"  # 업데이트하고 다시 켜졌다는 표시. 이미 열린 창이 다시 이어진다
CLOSE_SECONDS = 5  # 새로 고침도 잠깐 끊긴다. 이만큼 기다려 보고 끈다
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
ACTIONS = ("deploy", "rollback", "start", "stop")


class Server(PatientBind, ThreadingHTTPServer):
    allow_reuse_address = False  # 윈도우에서는 켜 두면 두 프로그램이 같은 포트를 열 수 있다

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # 답하는 중에 창을 닫은 것은 오류가 아니다
            super().handle_error(request, client_address)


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


def make_handler(address, port, job, pages, restart):
    # 시작할 때 있는 파일만 내준다. 주소를 경로로 쓰지 않아서 ui 폴더 밖은 열 수 없다
    files = {"/" + file.relative_to(UI).as_posix(): file for file in UI.rglob("*") if file.suffix in CONTENT_TYPES}
    files["/"] = files["/index.html"]
    started_at = time.time_ns()  # 업데이트한 화면이 예전 프로그램과 새 프로그램을 구분한다
    allowed_hosts = (f"127.0.0.1:{port}", f"localhost:{port}")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") not in allowed_hosts:
                self.reply(403, {"error": "허용하지 않은 주소"})
            elif self.path in files:
                file = files[self.path]
                self.reply(200, file.read_bytes(), CONTENT_TYPES[file.suffix])
            elif self.path == "/icon.ico":
                self.reply(200, ICON.read_bytes(), "image/x-icon")
            elif self.path == "/api/name":
                self.reply(200, {"name": NAME, "started": started_at})
            elif self.path == "/api/open":
                self.stay_connected()
            elif self.path == "/api/help":
                self.reply(200, {"faq": read_faq(), "version": repo.app_version()["text"], "home": repo.HOME})
            elif self.path == "/api/settings":
                self.reply(200, {"app": repo.app_version(), "address": address, "terminal": terminal_name()})
            elif self.path == "/api/update":
                self.reply(200, repo.find_update())
            elif self.path == "/api/job":
                self.reply(200, job.read())
            elif self.path in ("/api/state", "/api/board"):
                try:
                    self.reply(200, (read_state if self.path == "/api/state" else read_board)(address))
                except BoardError as error:
                    self.reply(503 if isinstance(error, Unreachable) else 502, {"error": str(error)})
            elif self.path.startswith("/api/ask/"):
                try:
                    self.reply(200, prepare_question(address, self.path.removeprefix("/api/ask/")))
                except BoardError as error:
                    self.reply(502, {"error": str(error)})
            elif self.path.startswith("/api/run/"):
                try:
                    self.reply(200, {"report": read_run(address, self.path.removeprefix("/api/run/"))})
                except BoardError as error:
                    self.reply(502, {"error": str(error)})
            elif self.path.startswith("/api/log/"):
                run = self.path.removeprefix("/api/log/")
                try:
                    self.reply(200, read_log(address, run), "application/gzip", f"{run}.jsonl.gz")
                except BoardError as error:
                    self.reply(404, {"error": str(error)})
            else:
                self.reply(404, {"error": "없는 주소"})

        def do_POST(self):
            # 다른 웹사이트가 이 화면 몰래 배포를 누르지 못하게 한다. 다른 사이트는 X-Ops 머리글을 붙여 보낼 수 없다
            if self.headers.get("Host") not in allowed_hosts or self.headers.get("X-Ops") != "1":
                return self.reply(403, {"error": "허용하지 않은 요청"})
            if self.path == "/api/open-lab":
                subprocess.Popen([sys.executable, str(LAB)], cwd=LAB.parent, creationflags=NO_WINDOW)
                return self.reply(202, {"error": ""})
            if self.path == "/api/update":
                return self.update()
            if self.path == "/api/address":
                return self.change_address()
            if self.path == "/api/first-screen":
                if job.read()["running"]:
                    return self.reply(409, {"error": "보드 작업이 끝난 뒤에 할 수 있습니다."})
                os.environ[FIRST_SCREEN] = "1"  # 다시 켜지는 프로그램이 이어받는다
                self.reply(202, {"error": ""})
                return restart()
            if self.path == "/api/terminal":
                try:
                    open_board_terminal(address)
                except OSError as error:
                    return self.reply(500, {"error": f"터미널을 열지 못했습니다: {error}"})
                return self.reply(202, {"error": ""})
            action = self.path.removeprefix("/api/do/")
            try:
                if self.path == "/api/ask":
                    ask_in_terminal(address, *self.read_body("tool", "run", "text"))
                    return self.reply(202, {"error": ""})
                if self.path == "/api/mode":
                    mode, password = self.read_body("mode", "password")
                seen = self.read_body("commit")[0] if action == "deploy" else None
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            if self.path == "/api/mode":
                work = lambda say: change_mode(address, mode, password, say)
            elif action in ACTIONS:
                work = lambda say: act(address, action, say, seen)
            else:
                return self.reply(404, {"error": "없는 동작"})
            started = job.start(work)
            self.reply(202 if started else 409, {"error": "" if started else "다른 작업이 진행 중입니다."})

        def update(self):
            if job.read()["running"]:
                return self.reply(409, {"error": "보드 작업이 끝난 뒤에 업데이트할 수 있습니다."})
            try:
                repo.update()
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            self.reply(202, {"error": ""})
            restart()

        def change_address(self):
            """주소를 잘못 적었을 때 앱 안에서 고칠 수 있어야 한다. 저장하고 다시 켜서 새 주소로 연다."""
            if job.read()["running"]:
                return self.reply(409, {"error": "보드 작업이 끝난 뒤에 바꿀 수 있습니다."})
            try:
                save_address(self.read_body("address")[0].strip())
            except BoardError as error:
                return self.reply(400, {"error": str(error)})
            self.reply(202, {"error": ""})
            restart()

        def read_body(self, *names):
            """받은 JSON에서 글자 값만 차례로 꺼낸다."""
            try:
                wanted = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), MAX_BODY)))
                return [str(wanted[name]) for name in names]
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
            return json.load(response).get("name") in (NAME, START_NAME)
    except (OSError, ValueError, AttributeError):
        return False


def serve(address, port, show=open_window):
    """화면을 열고, 화면이 모두 닫힐 때까지 돈다. 하던 배포가 있으면 마치고 끝난다."""
    url = f"http://127.0.0.1:{port}"
    if is_already_open(url):
        if not bring_to_front():
            show(url)
        return
    job, pages, updated = Job(), OpenPages(), threading.Event()
    try:
        server = Server(("127.0.0.1", port), make_handler(address, port, job, pages, updated.set))
    except OSError as error:
        raise BoardError(f"화면을 열 수 없습니다. 다른 프로그램이 포트 {port}을(를) 쓰고 있을 수 있습니다.\n{error}") from None

    def close_when_unused():
        while not updated.is_set() and not pages.all_closed() or job.read()["running"]:
            time.sleep(1)
        server.shutdown()

    threading.Thread(target=close_when_unused, daemon=True).start()
    if not os.environ.pop(RESTARTED, None):
        show(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    if updated.is_set():  # 새로 받은 코드는 새 프로그램으로 켜야 쓰인다. 포트를 놓은 뒤라야 겹치지 않는다
        subprocess.Popen([sys.executable, *sys.argv], env={**os.environ, RESTARTED: "1"}, creationflags=NO_WINDOW)
