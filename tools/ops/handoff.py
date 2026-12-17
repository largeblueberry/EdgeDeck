"""실행 하나의 사실을 AI에게 물어볼 글 하나로 만든다. 웹 AI에 붙여 넣기와 터미널의 AI가 같은 글을 쓴다.

웹 AI는 코드도 기록도 볼 수 없다. 그래서 이 글만 읽고도 무슨 프로그램이고 무엇이 기록되지 않았는지 알 수 있어야 한다.
원인 추측은 넣지 않는다. 먼저 넣으면 AI가 그 쪽으로 끌려간다.
"""
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from explain import ACTION_NAMES

FOLDER = Path(__file__).with_name("ask")  # Git에서 제외
NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
MAX_MISSES = 40
KEEP_SECONDS = 7 * 24 * 3600

# 터미널에서 부를 수 있는 AI. 파일을 고치거나 명령을 실행하기 전에 사람에게 묻는 방식으로 연다
TOOLS = {"claude": ["--permission-mode", "manual"], "agy": ["--mode", "plan", "-i"]}

HOW_TO_ANSWER = """\
## 답하는 방법
- 기록에서 확인되는 것, 추측, 그 추측을 확인할 방법을 나눠서 써 주세요.
- 기록에 없는 것을 사실처럼 쓰지 마세요. 아래 "기록에 없는 것"에 원인이 있을 수 있습니다.
- 그 시간에 보드에서 무엇을 하고 있었는지 알아야 하면 먼저 저에게 물어봐 주세요.
- 명령어에 익숙하지 않은 사람도 이해할 수 있게 한국어로 써 주세요."""

PROGRAM = """\
## 이 프로그램이 하는 일
- Jetson 보드에서 도는 Python 프로그램입니다. 정해진 속도로 한 장씩 물체 인식 모델(TensorRT)을 돌립니다. 지금은 카메라 대신 무작위 입력을 씁니다.
- "걸린 시간"은 입력을 GPU로 복사하고, 추론하고, 결과를 가져오는 데 걸린 시간입니다.
- 제때 시작하지 못한 차례는 몰아서 처리하지 않고 건너뜁니다. 이것이 "놓친 장면"입니다. 그래서 추론이 빨라도 프로그램이 늦게 깨어나면 놓칩니다.
- "보통"은 중앙값이고 "느릴 때"는 p99(100장 중 느린 쪽 한 장)입니다."""


def moment(ts, form="%H:%M:%S"):
    return f"{datetime.fromtimestamp(ts):{form}}"


def table(header, rows):
    return "\n".join(" | ".join(str(cell) for cell in row) for row in [header, *rows])


def suggest_question(run, report):
    if not run["live"] and run["ended"]["level"] == "bad":
        return "이 프로그램이 왜 꺼졌을까요? 다시 꺼지지 않게 하려면 무엇을 확인해야 하나요?"
    if report and any(item["missed"] for item in report["moments"]):
        return "이 실행에서 장면을 놓친 원인이 무엇일까요? 무엇부터 확인하면 좋을까요?"
    if report and report["moments"]:
        return "이 실행에서 속도가 바뀐 원인이 무엇일까요?"
    return "이 실행 기록에서 더 살펴볼 점이 있나요?"


def points_table(report):
    """기록하지 않은 값의 칸은 만들지 않는다. 빈 칸을 0으로 읽을 수 있다."""
    columns = [("보통 ms", "usual"), ("느릴 때 ms", "slow"), ("온도 °C", "temp_c"), ("GPU 클럭 MHz", "gpu_mhz"), ("남은 메모리 MB", "mem_free_mb")]
    columns = [(name, key) for name, key in columns if any(point.get(key) is not None for point in report["points"])]
    return table(["시각", *(name for name, _ in columns)],
                 [[moment(report["started_ts"] + point["t"]), *(point.get(key, "") for _, key in columns)] for point in report["points"]])


def build(run, report, runs, history, board, commits):
    """질문을 뺀 나머지 글. commits는 바로 앞 버전에서 보드 코드가 바뀐 커밋 제목들, 모르면 None."""
    about = run["about"] or {"commit": "모름", "subject": ""}
    sections = ["아래는 로봇 보드에서 돈 프로그램의 실행 하나를 도구가 요약한 것입니다. 기록에서 확인된 사실만 있고 원인 추측은 넣지 않았습니다.",
                HOW_TO_ANSWER, PROGRAM]

    versions = [f"- {item['name']}: {item['value'] or '설치되지 않음'}" for item in board["versions"]]
    sections.append("## 보드 (지금 설치된 것)\n" + "\n".join(versions))

    lines = [f"- 버전: {about['commit'][:7]} {about['subject']}", f"- 시작: {moment(run['started_ts'], '%Y-%m-%d %H:%M:%S')}"]
    if report:
        lines += [f"- 결론: {report['title']}. {report['detail']}".rstrip(), *(f"- {name}: {value}" for name, value in report["facts"])]
    if run["live"]:
        lines.append("- 끝: 아직 돌고 있음")
    else:
        lines.append(f"- 끝: {run['ended']['title']}. {run['ended']['why']}")
        lines += [f"- 끝난 근거: {text}" for text in run["ended"]["evidence"]]
    sections.append("## 이 실행\n" + "\n".join(lines))

    if report:
        found = [f"- {moment(item['ts'])}" + (f"~{moment(item['end_ts'])}" if item["end_ts"] else "부터")
                 + f": {item['title']}. {item['detail']} {item['why']}".rstrip() for item in report["moments"]]
        sections.append("## 눈여겨볼 때\n" + ("\n".join(found) or "- 속도가 눈에 띄게 변한 때가 없음"))
        misses = report["misses"]
        if misses:
            more = f"\n(모두 {len(misses)}번 중 처음 {MAX_MISSES}번)" if len(misses) > MAX_MISSES else ""
            sections.append("## 장면을 놓친 때\n" + table(
                ["시각", "놓친 장면", "그 1초에서 가장 오래 걸린 추론 ms", "그 1초에서 두 추론이 끝난 간격의 최대 ms"],
                [[moment(report["started_ts"] + miss["t"]), miss["count"], miss["slowest_ms"], miss["gap_ms"]] for miss in misses[:MAX_MISSES]]) + more)
        sections.append("## 기록에 없는 것\n" + "\n".join(f"- {name}" for name in report["missing"]))

    if commits:
        sections.append("## 바로 앞 버전에서 바뀐 것 (커밋 제목)\n" + "\n".join(f"- {text}" for text in commits))
    near = [entry for entry in history if run["started_ts"] - 60 <= entry["ts"] <= run["last_ts"] + 60]
    if near:
        sections.append("## 이 무렵 도구에서 한 일\n" + "\n".join(
            f"- {moment(entry['ts'])} {ACTION_NAMES[entry['action']]} {entry.get('mode') or ''} {'성공' if entry['ok'] else '실패: ' + str(entry['reason'])}".replace("  ", " ")
            for entry in sorted(near, key=lambda entry: entry["ts"])))
    others = [other for other in runs if other["run"] != run["run"]]
    if others:
        sections.append("## 같은 보드의 다른 실행 (걸린 시간은 각 실행의 마지막 약 45초)\n" + table(
            ["시작", "버전", "전원 모드", "돈 시간(초)", "평균 ms", "느릴 때 ms", "켠 직후를 뺀 놓친 장면", "끝"],
            [[moment(other["started_ts"], "%m-%d %H:%M"), (other["release"] or "?")[:7], other["power_mode"], round(other["seconds"]),
              other["mean_ms"], other["p99_ms"], other["skipped_after_warmup"],
              "돌고 있음" if other["live"] else other["ended"]["title"]] for other in others]))
    if report:
        sections.append(f"## 시간에 따른 값 ({report['point_seconds']}초마다)\n" + points_table(report))
    return hide_account("\n\n".join(sections))


def hide_account(text):
    """오류 문장에 든 경로에서 계정 이름을 지운다."""
    return re.sub(r"/home/[^/\s'\"]+", "~", text)


def installed_tools():
    return [name for name in TOOLS if shutil.which(name)]


def open_terminal(tool, run, text, raw, folder):
    """글과 원본 기록을 파일로 두고 새 터미널에서 AI를 연다. 글은 명령줄에 넣지 않는다. 길고 따옴표가 섞여 있다."""
    FOLDER.mkdir(exist_ok=True)
    for old in FOLDER.iterdir():  # 원본 기록은 하나에 수십 MB다. 쌓이지 않게 지난 것을 지운다
        if time.time() - old.stat().st_mtime > KEEP_SECONDS:
            old.unlink()
    question, log = FOLDER / f"{run}.md", FOLDER / f"{run}.jsonl"
    question.write_text(text, encoding="utf-8")
    log.write_bytes(raw)
    place = FOLDER.relative_to(folder).as_posix()
    prompt = (f"{place}/{run}.md 파일을 읽고 맨 위의 질문에 답해 주세요. 더 필요하면 원본 기록 {place}/{run}.jsonl과 robot 폴더의 코드를 보세요. "
              "파일을 고치거나 보드에 접속하지 마세요.")
    subprocess.Popen([shutil.which(tool), *TOOLS[tool], prompt], cwd=folder, creationflags=NEW_CONSOLE)
