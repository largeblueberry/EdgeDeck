"""처음 켤 때의 화면: 예시로 둘러보기, 또는 내 보드 연결하기. 보드 주소가 저장돼 있으면 나오지 않는다.

브라우저에서 묻는다. tkinter 입력칸은 Windows에서 한글이 합쳐지지 않고, 설치 파일의 Python과 화면 모양을 맞추기도 쉽다.
고르면 같은 창이 본 화면(web.py)으로 넘어간다. 창을 두 번 띄우지 않는다.
본 화면과 같은 포트를 쓴다. 그래서 예시 화면의 "첫 화면으로"는 같은 주소를 다시 열기만 하면 되고,
첫 화면이 떠 있을 때 아이콘을 또 누르면 포트가 이미 쓰이는 것으로 알아챈다.
"""
import json
import secrets
import time
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from board import BoardError, save_address

WAIT_SECONDS = 30 * 60  # 창이 열려 있어도 이만큼 지나면 기다리기를 그만둔다
FIRST_OPEN_SECONDS = 60  # 창이 처음 열릴 때까지 기다리는 시간(web.FIRST_OPEN_SECONDS와 같다)
GONE_SECONDS = 15  # 창이 이만큼 말이 없으면 닫힌 것으로 본다. 창은 5초마다 알린다.
# 오래 남아 있으면 설치 파일이 "실행 중"이라며 지우기와 다시 깔기를 막는다(AppMutex)
NAME = "jetson-ops-start"  # 본 화면(web.NAME)과 구분한다. web.START_NAME과 같아야 한다

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>Jetson Ops</title><style>
body {{ background: #ffffff; color: #1a1a1a; font: 15px/1.55 "Malgun Gothic", system-ui, sans-serif; max-width: 640px; margin: 0 auto; padding: 40px 24px; }}
h1 {{ font-size: 1.5rem; margin: 0 0 4px; }} .dim {{ color: #5c5c5c; }} .bad {{ color: #b3261e; }}
.choice {{ border: 1px solid #dedede; border-radius: 8px; padding: 18px 20px; margin-top: 16px; }}
.choice h2 {{ font-size: 1.05rem; margin: 0 0 4px; }}
input {{ box-sizing: border-box; width: 100%; font: inherit; padding: 8px 10px; margin: 8px 0; border: 1px solid #dedede; border-radius: 6px; }}
button {{ font: inherit; font-weight: 600; min-height: 40px; padding: 7px 16px; border: 1px solid #dedede; border-radius: 6px; background: #ffffff; cursor: pointer; }}
button.main {{ background: #1f1f1f; color: #ffffff; border-color: #1f1f1f; }}
</style></head><body>
<h1>Jetson Ops</h1><p class="dim">처음 켜셨네요. 어떻게 시작할지 골라 주세요.</p>
<form method="post" action="/{token}" class="choice">
<h2>예시로 둘러보기</h2><p class="dim">보드 없이 지어낸 값으로 화면을 봅니다. 다음에 켜면 다시 묻습니다.</p>
<button name="choice" value="demo">둘러보기</button>
</form>
<form method="post" action="/{token}" class="choice">
<h2>내 보드 연결하기</h2><p class="dim">보드의 계정과 주소를 적어 주세요. 예: jetson@192.168.0.10</p>
<input name="address" value="{address}" placeholder="계정@주소" required autofocus>
<p class="bad">{error}</p>
<button class="main" name="choice" value="board">연결하기</button>
</form>
<script>setInterval(() => fetch("/api/alive", {{ cache: "no-store" }}).catch(() => {{}}), 5000);  // 창이 열려 있다고 알린다</script>
</body></html>
"""

# 본 화면이 뜰 때까지 기다렸다가 넘어간다. 첫 화면이 아직 답하는 동안에는 넘어가지 않는다
MOVING = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>Jetson Ops</title></head>
<body style="font: 15px 'Malgun Gothic', sans-serif; padding: 40px; background: #fff; color: #1a1a1a">
<p>여는 중입니다.</p>
<script>
(async () => {{
  for (let i = 0; i < 60; i++) {{
    try {{
      const answer = await (await fetch("{url}/api/name", {{ cache: "no-store" }})).json();
      if (answer.name === "jetson-ops") {{ location.replace("{url}/"); return; }}
    }} catch {{}}
    await new Promise(resolve => setTimeout(resolve, 500));
  }}
  document.body.textContent = "화면을 열지 못했습니다. 이 창을 닫고 Jetson Ops를 다시 켜 주세요.";
}})();
</script></body></html>
"""


class PatientBind:
    """포트를 열다 WinError 10014(잘못된 주소)가 나면 잠깐 쉬고 새 소켓으로 다시 연다. web.Server도 쓴다.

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


class Server(PatientBind, HTTPServer):
    allow_reuse_address = False  # 윈도우에서는 켜 두면 두 프로그램이 같은 포트를 열 수 있다(web.Server와 같다)


def ask(open_url, next_url, port=0, show=True):
    """고른 것을 ("demo", None) 또는 ("board", 주소)로 돌려준다. 창을 닫고 시간이 지나면 None.

    next_url은 고른 뒤 이 창이 넘어갈 본 화면의 주소다. show가 False면 창을 띄우지 않는다(열린 창이 스스로 온다).
    포트가 이미 쓰이고 있으면 OSError. 이 PC 안(127.0.0.1)에서만 열리고, 다른 웹페이지가 몰래 보내지 못하게
    고르는 요청에는 한 번 쓰고 버리는 주소(token)를 쓴다. 보는 것은 /로도 된다. 다른 사이트는 답을 읽을 수 없다.
    """
    token, answer, seen = secrets.token_urlsafe(16), {}, {}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body, kind="text/html"):
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            seen["last"] = time.monotonic()
            if self.path == "/api/alive":
                return self._send("{}", "application/json")
            if self.path == "/api/name":
                return self._send(json.dumps({"name": NAME}), "application/json")
            if self.path not in ("/", f"/{token}"):
                return self.send_error(404)
            self._send(PAGE.format(token=token, address="", error=""))

        def do_POST(self):
            if self.path != f"/{token}":
                return self.send_error(404)
            form = parse_qs(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 4096)).decode("utf-8"))
            choice, address = form.get("choice", [""])[0], form.get("address", [""])[0].strip()
            if choice == "board":
                try:
                    save_address(address)
                except BoardError as error:
                    return self._send(PAGE.format(token=token, address=escape(address), error=escape(str(error))))
                answer["choice"] = ("board", address)
            elif choice == "demo":
                answer["choice"] = ("demo", None)
            else:
                return self._send(PAGE.format(token=token, address="", error=""))
            self._send(MOVING.format(url=next_url))

        def log_message(self, *_):
            pass  # 창이 없는 프로그램이라 찍을 곳이 없다

    with Server(("127.0.0.1", port), Handler) as server:
        server.timeout = 1
        if show:
            open_url(f"http://127.0.0.1:{server.server_port}/{token}")
        started = time.monotonic()

        def waiting():
            now = time.monotonic()
            if "choice" in answer or now - started > WAIT_SECONDS:
                return False
            if "last" not in seen:
                return now - started < FIRST_OPEN_SECONDS
            return now - seen["last"] < GONE_SECONDS

        while waiting():
            server.handle_request()
    return answer.get("choice")
