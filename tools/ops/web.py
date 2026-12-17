"""노트북에서만 열리는 화면. 일은 모두 ops.py의 함수가 하고, 여기서는 주고받기만 한다."""
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from board import BoardError
from ops import act, read_state, summarize

PAGE = Path(__file__).with_name("index.html")
ACTIONS = ("deploy", "rollback", "start", "stop")


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # 윈도우에서는 켜 두면 두 프로그램이 같은 포트를 열 수 있다


class Job:
    """한 번에 하나만 돌린다. 화면은 진행 상황을 물어보기만 한다."""

    def __init__(self, address):
        self._address = address
        self._lock = threading.Lock()
        self._state = {"running": False, "steps": [], "ok": None, "message": ""}

    def read(self):
        with self._lock:
            return {**self._state, "steps": list(self._state["steps"])}

    def start(self, action):
        with self._lock:
            if self._state["running"]:
                return False
            self._state = {"running": True, "steps": [], "ok": None, "message": ""}
        threading.Thread(target=self._run, args=(action,), daemon=True).start()
        return True

    def _say(self, text):
        with self._lock:
            self._state["steps"].append(text)

    def _run(self, action):
        try:
            entry = act(self._address, action, self._say)
            ok, message = entry["ok"], summarize(entry)
        except BoardError as error:
            ok, message = False, str(error)
        except Exception as error:  # 예상 못 한 오류여도 화면이 "진행 중"에 멈춰 있지 않게 한다
            ok, message = False, f"{type(error).__name__}: {error}"
        with self._lock:
            self._state.update(running=False, ok=ok, message=message)


def make_handler(address, port):
    job = Job(address)
    allowed_hosts = (f"127.0.0.1:{port}", f"localhost:{port}")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") not in allowed_hosts:
                self.reply(403, {"error": "허용하지 않은 주소"})
            elif self.path == "/":
                self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/job":
                self.reply(200, job.read())
            elif self.path == "/api/state":
                try:
                    self.reply(200, read_state(address))
                except BoardError as error:
                    self.reply(502, {"error": str(error)})
            else:
                self.reply(404, {"error": "없는 주소"})

        def do_POST(self):
            # 다른 웹사이트가 이 화면 몰래 배포를 누르지 못하게 한다. 다른 사이트는 X-Ops 머리글을 붙여 보낼 수 없다
            if self.headers.get("Host") not in allowed_hosts or self.headers.get("X-Ops") != "1":
                return self.reply(403, {"error": "허용하지 않은 요청"})
            action = self.path.removeprefix("/api/do/")
            if action not in ACTIONS:
                return self.reply(404, {"error": "없는 동작"})
            started = job.start(action)
            self.reply(202 if started else 409, {"error": "" if started else "다른 작업이 진행 중입니다."})

        def reply(self, status, body, content_type="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def serve(address, port, open_browser=True):
    try:
        server = Server(("127.0.0.1", port), make_handler(address, port))
    except OSError as error:
        raise BoardError(f"화면을 열 수 없습니다 (포트 {port}): {error}\n"
                         "이미 열려 있으면 그 창을 쓰고, 아니면 --port로 다른 번호를 쓰세요.") from None
    url = f"http://127.0.0.1:{port}"
    print(f"{url}  이 창을 닫으면 화면도 멈춥니다.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
