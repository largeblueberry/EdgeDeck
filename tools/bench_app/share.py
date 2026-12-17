"""고른 결과를 파일 하나짜리 웹 페이지로 만든다. 보드 주소와 계정은 들어가지 않는다."""
from datetime import datetime
from html import escape
from pathlib import Path

SHARED = Path(__file__).resolve().parent / "shared"  # Git에서 제외

COLUMNS = [
    ("date", "날짜"), ("mode", "전원 모드"), ("condition", "조건"), ("model", "모델"), ("seconds", "시간"),
    ("mean", "평균 지연 (ms)"), ("p99", "p99 지연 (ms)"), ("max", "최대 지연 (ms)"), ("fps", "FPS"),
    ("skipped", "놓친 프레임"), ("clock", "GPU 클럭 (MHz)"), ("power", "전력 (W)"), ("temp", "온도 (°C)"),
    ("overcurrent", "과전류 횟수"),
]
TIMELINE = [("from_s", "시작 (초)"), ("mean_ms", "평균 지연 (ms)"), ("p99_ms", "p99 지연 (ms)"),
            ("temp_c_max", "최고 온도 (°C)"), ("gpu_mhz_mean", "GPU 클럭 (MHz)"), ("power_w_mean", "전력 (W)")]

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>
:root {{ color-scheme: light dark; }}
body {{ font: 16px/1.6 "Malgun Gothic", system-ui, sans-serif; max-width: 1100px; margin: 0 auto; padding: 32px 20px; }}
h1 {{ font-size: 1.6rem; margin-bottom: 0; }} h2 {{ font-size: 1.15rem; margin-top: 2rem; }}
.scroll {{ overflow-x: auto; }} table {{ border-collapse: collapse; font-variant-numeric: tabular-nums; }}
th, td {{ border-bottom: 1px solid #8886; padding: 8px 12px; text-align: left; white-space: nowrap; }}
.note {{ opacity: .75; }} summary {{ cursor: pointer; margin: .6rem 0; }}
</style></head><body>
<h1>{title}</h1><p class="note">{created} 작성</p>
{memo}
<div class="scroll">{table}</div>
{timelines}
<h2>읽는 법</h2><ul>
<li>무작위 입력으로 모델 추론만 잰 값이다. 카메라, 전처리, 후처리는 빠져 있어 실제 작업은 더 느리다.</li>
<li>p99는 100번 중 99번이 이보다 빨랐다는 뜻이다.</li>
<li>"안 잼"은 0이 아니라 기록하지 않았다는 뜻이다.</li>
</ul></body></html>
"""


def _table(columns, rows):
    head = "".join(f"<th>{escape(label)}</th>" for _, label in columns)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(row.get(key, '')))}</td>" for key, _ in columns) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def make_page(results, title, memo):
    timelines = "".join(
        f"<details><summary>{escape(r['date'])} · {escape(r['mode'])} · {escape(r['condition'])}: 30초마다의 변화</summary>"
        f"<div class='scroll'>{_table(TIMELINE, r['timeline'])}</div></details>"
        for r in results if len(r["timeline"]) > 1
    )
    now = datetime.now()
    page = PAGE.format(
        title=escape(title), created=now.strftime("%Y-%m-%d %H:%M"), table=_table(COLUMNS, results),
        memo=f"<p>{escape(memo)}</p>" if memo else "",
        timelines=f"<h2>시간에 따른 변화</h2>{timelines}" if timelines else "",
    )
    SHARED.mkdir(exist_ok=True)
    path = SHARED / f"{now:%Y-%m-%dT%H%M%S}.html"
    path.write_text(page, encoding="utf-8")
    return path
