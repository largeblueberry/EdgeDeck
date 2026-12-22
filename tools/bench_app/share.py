"""고른 결과를 파일 하나짜리 웹 페이지로 만든다. 보드 주소와 계정은 들어가지 않는다."""
from datetime import datetime
from html import escape

import paths  # 실험실(app.py)이 tools/ops를 경로에 넣는다

COLUMNS = [
    ("date", "날짜"), ("board", "보드"), ("mode", "전원 모드"), ("condition", "조건"), ("model", "모델"), ("seconds", "시간"),
    ("mean", "평균 지연 (ms)"), ("p99", "p99 지연 (ms)"), ("max", "최대 지연 (ms)"), ("fps", "FPS"),
    ("skipped", "놓친 프레임"), ("clock", "클럭 (MHz)"), ("power", "전력 (W)"), ("temp", "온도 (°C)"),
    ("slowed", "속도를 낮춘 이유"),
]
TIMELINE = [("from_s", "시작 (초)"), ("mean_ms", "평균 지연 (ms)"), ("p99_ms", "p99 지연 (ms)"),
            ("temp_c_max", "최고 온도 (°C)"), ("clock", "클럭 (MHz)"), ("power_w_mean", "전력 (W)")]

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>
:root {{ color-scheme: light; }}  /* 보고서는 화면 설정과 상관없이 흰 바탕, 검은 글씨. 인쇄해도 같다 */
body {{ font: 16px/1.6 "Malgun Gothic", system-ui, sans-serif; max-width: 1100px; margin: 0 auto; padding: 32px 20px;
       background: #ffffff; color: #1a1a1a; }}
.top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }}
#download {{ font: inherit; font-weight: 600; padding: 7px 16px; border: 1px solid #1f1f1f; border-radius: 6px;
            background: #1f1f1f; color: #ffffff; cursor: pointer; white-space: nowrap; }}
@media print {{ #download {{ display: none; }} }}
h1 {{ font-size: 1.6rem; margin-bottom: 0; }} h2 {{ font-size: 1.15rem; margin-top: 2rem; }}
.scroll {{ overflow-x: auto; }} table {{ border-collapse: collapse; font-variant-numeric: tabular-nums; }}
th, td {{ border-bottom: 1px solid #dedede; padding: 8px 12px; text-align: left; white-space: nowrap; }}
.note {{ opacity: .75; }} summary {{ cursor: pointer; margin: .6rem 0; }}
</style></head><body>
<div class="top"><div><h1>{title}</h1><p class="note">{created} 작성</p></div>
<button id="download" type="button">보고서 다운로드</button></div>
{memo}
<div class="scroll">{table}</div>
{timelines}
<h2>읽는 법</h2><ul>
<li>무작위 입력으로 모델 추론만 잰 값이다. 카메라, 전처리, 후처리는 빠져 있어 실제 작업은 더 느리다.</li>
<li>Jetson은 GPU(TensorRT), 라즈베리파이는 CPU(ONNX Runtime)로 돌린다. 클럭도 각각 GPU와 CPU의 값이다.</li>
<li>모델 이름이 같아도 입력 크기가 다르면 속도를 바로 비교할 수 없다.</li>
<li>"다른 일 N%"는 재기 전부터 다른 프로그램이 CPU를 쓰고 있었다는 뜻이다. 그만큼 느리게 나올 수 있다.</li>
<li>p99는 100번 중 99번이 이보다 빨랐다는 뜻이다.</li>
<li>"안 잼"은 0이 아니라 기록하지 않았다는 뜻이다.</li>
</ul>
<script>
// 이 페이지를 파일 하나로 내려받는다. 브라우저의 다운로드 폴더에 저장된다. 받은 파일에는 이 버튼을 넣지 않는다
document.getElementById("download").onclick = () => {{
  const copy = document.documentElement.cloneNode(true);
  copy.querySelector("#download").remove();
  copy.querySelector("script").remove();
  const file = new Blob(["<!DOCTYPE html>\\n" + copy.outerHTML], {{ type: "text/html" }});
  const link = Object.assign(document.createElement("a"), {{ href: URL.createObjectURL(file), download: "{filename}" }});
  link.click();
  URL.revokeObjectURL(link.href);
}};
</script></body></html>
"""


def _table(columns, rows):
    head = "".join(f"<th>{escape(label)}</th>" for _, label in columns)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(row.get(key, '')))}</td>" for key, _ in columns) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def make_page(results, title, memo):
    timelines = "".join(
        f"<details><summary>{escape(r['date'])} · {escape(r['board'])} · {escape(r['model'])} · {escape(r['condition'])}: 30초마다의 변화</summary>"
        f"<div class='scroll'>{_table(TIMELINE, r['timeline'])}</div></details>"
        for r in results if len(r["timeline"]) > 1
    )
    now = datetime.now()
    filename = f"edgedeck-report-{now:%Y%m%d-%H%M%S}.html"
    page = PAGE.format(filename=filename,
        title=escape(title), created=now.strftime("%Y-%m-%d %H:%M"), table=_table(COLUMNS, results),
        memo=f"<p>{escape(memo).replace(chr(10), '<br>')}</p>" if memo else "",  # 여러 줄 설명의 줄바꿈을 지킨다
        timelines=f"<h2>시간에 따른 변화</h2>{timelines}" if timelines else "",
    )
    folder = paths.reports()  # 앱 폴더가 아니라 데이터 폴더
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    path.write_text(page, encoding="utf-8")
    return path


# --- 제목과 설명을 브라우저에서 받기 ---
# tkinter 입력칸은 Windows에서 한글 자음과 모음이 합쳐지지 않는다. 브라우저는 입력기를 제대로 다룬다.

FORM = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>보고서 만들기</title><style>
body {{ background: #ffffff; color: #1a1a1a; font: 16px/1.6 "Malgun Gothic", system-ui, sans-serif; max-width: 720px; margin: 0 auto; padding: 32px 20px; }}
label {{ display: block; margin-top: 1rem; font-weight: bold; }} small {{ font-weight: normal; opacity: .7; }}
input, textarea {{ box-sizing: border-box; width: 100%; font: inherit; padding: 8px; margin-top: 4px; }}
textarea {{ min-height: 14rem; resize: vertical; }} .buttons {{ margin-top: 1rem; display: flex; gap: 8px; }}
button {{ font: inherit; padding: 6px 18px; }}
</style></head><body>
<h1>보고서 만들기</h1><p>고른 결과 {count}개로 보고서를 만듭니다. 다 만든 뒤 '보고서 다운로드'를 누르면 다운로드 폴더에 저장됩니다.</p>
<form method="post" action="/{token}">
<label>페이지 제목<input name="title" value="{title}" required autofocus></label>
<label>설명 <small>비워도 됩니다</small><textarea name="memo"></textarea></label>
<div class="buttons"><button type="submit">만들기</button><button type="submit" name="cancel" value="1" formnovalidate>취소</button></div>
</form></body></html>
"""
DONE = '<!DOCTYPE html><meta charset="utf-8"><p style="font:16px sans-serif;padding:32px">{text} 이 탭은 닫아도 됩니다.</p>'
WAIT_SECONDS = 15 * 60  # 탭을 닫아 버려도 이만큼 지나면 기다리기를 그만둔다


def ask_in_browser(results, open_url, title="추론 속도 측정"):
    """브라우저에 입력 화면을 띄우고, 만든 페이지의 경로를 돌려준다. 취소하거나 시간이 지나면 None.

    오래 기다리므로 화면 스레드가 아닌 곳에서 부른다. 이 PC 안(127.0.0.1)에서만 열리고,
    다른 웹페이지가 몰래 보내지 못하게 한 번 쓰고 버리는 주소(token)를 쓴다.
    """
    import secrets
    import time
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs

    token, answer = secrets.token_urlsafe(16), {}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != f"/{token}":
                return self._send(404, "")
            self._send(200, FORM.format(token=token, title=escape(title), count=len(results)))

        def do_POST(self):
            if self.path != f"/{token}":
                return self._send(404, "")
            form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8"))
            if form.get("cancel"):
                answer["path"] = None
                return self._send(200, DONE.format(text="취소했습니다."))
            path = make_page(results, form.get("title", [""])[0].strip() or title, form.get("memo", [""])[0].strip())
            answer["path"] = path
            # 만든 페이지를 바로 보여 준다. 파일은 데이터 폴더의 reports에 남는다
            self._send(200, path.read_text(encoding="utf-8"))

        def log_message(self, *_):
            pass  # 앱 콘솔에 접속 기록을 찍지 않는다

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 1
        open_url(f"http://127.0.0.1:{server.server_port}/{token}")
        deadline = time.monotonic() + WAIT_SECONDS
        while "path" not in answer and time.monotonic() < deadline:
            server.handle_request()
    return answer.get("path")
