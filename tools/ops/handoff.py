"""실행 하나의 사실을 AI에게 물어볼 글 하나로 만든다. 웹 AI에 붙여 넣기와 터미널의 AI가 같은 글을 쓴다.

웹 AI는 코드도 기록도 볼 수 없다. 그래서 이 글만 읽고도 무슨 프로그램이고 무엇이 기록되지 않았는지 알 수 있어야 한다.
원인 추측은 넣지 않는다. 먼저 넣으면 AI가 그 쪽으로 끌려간다.
"""
import re
import shutil
import subprocess
import time
from datetime import datetime

import paths
from environment import changes_text
from explain import ACTION_NAMES
NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
MAX_MISSES = 40
KEEP_SECONDS = 7 * 24 * 3600

# 터미널에서 부를 수 있는 AI. 파일을 고치거나 명령을 실행하기 전에 사람에게 묻는 방식으로 연다
TOOLS = {"claude": ["--permission-mode", "manual"], "agy": ["--mode", "plan", "-i"]}
# 저장소 밖의 글(데이터 폴더)을 읽게 허락하는 방법. 없는 AI는 읽을 때 사람에게 묻는다
ALLOW_FOLDER = {"claude": "--add-dir"}

HOW_TO_ANSWER = """\
## 답하는 방법
- 기록에서 확인되는 것, 추측, 그 추측을 확인할 방법을 나눠서 써 주세요.
- 기록에 없는 것을 사실처럼 쓰지 마세요. 아래 "기록에 없는 것"에 원인이 있을 수 있습니다.
- 그 시간에 보드에서 무엇을 하고 있었는지 알아야 하면 먼저 저에게 물어봐 주세요.
- 명령어에 익숙하지 않은 사람도 이해할 수 있게 한국어로 써 주세요."""

NO_PROGRAM = "- 이 버전에는 프로그램 설명이 없습니다. 무엇을 하는 프로그램인지, 기록을 어떻게 쓰는지 필요하면 저에게 물어봐 주세요."
WORDS = """\
- "놓친 장면"은 예정 시각에 처리하지 못해 건너뛴 차례입니다.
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


def build(run, report, runs, history, board, commits, program):
    """질문을 뺀 나머지 글. commits는 바로 앞 버전에서 보드 코드가 바뀐 커밋 제목들, 모르면 None.

    program은 그 버전의 ABOUT.md. 프로그램을 만든 사람이 코드와 함께 고치므로 이 도구는 내용을 모른다.
    """
    about = run["about"] or {"commit": "모름", "subject": ""}
    has_inference = bool(run.get("fps") or report)
    program_block = "## 이 프로그램이 하는 일\n" + (program or NO_PROGRAM) + ("\n" + WORDS if has_inference else "")
    sections = ["아래는 보드에서 돈 프로그램의 실행 하나를 도구가 요약한 것입니다. 기록에서 확인된 사실만 있고 원인 추측은 넣지 않았습니다.",
                HOW_TO_ANSWER, program_block]

    versions = [f"- {item['name']}: {item['value'] or '설치되지 않음'}" for item in board["versions"]]
    sections.append("## 보드 (지금 설치된 것)\n" + "\n".join(versions))
    if board.get("changes"):
        sections.append(f"## 마지막으로 정상 배포한 때({moment(board['good']['ts'], '%Y-%m-%d %H:%M')}) 뒤에 바뀐 설치 버전\n" + "\n".join(
            f"- {changes_text([item])}" for item in board["changes"]))

    lines = [f"- 버전: {about['commit'][:7]} {about['subject']}", f"- 시작: {moment(run['started_ts'], '%Y-%m-%d %H:%M:%S')}"]
    if report:
        lines += [f"- 결론: {report['title']}. {report['detail']}".rstrip(), *(f"- {name}: {value}" for name, value in report["facts"])]
    else:
        if run.get("temp_c") is not None:
            lines.append(f"- 최근 최고 온도: {run['temp_c']:.0f} °C")
        if run.get("mem_free_mb") is not None:
            lines.append(f"- 최근 최소 남은 메모리: {run['mem_free_mb'] / 1024:.1f} GB")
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
                ["시각", "놓친 장면", "바로 앞 장이 예정보다 늦게 시작한 ms", "바로 앞 장의 추론 ms", "추론이 끝난 뒤 멈춰 있던 ms (최소)"],
                [[moment(report["started_ts"] + miss["t"]), miss["count"], miss["late_ms"], miss["latency_ms"], miss["stall_ms"] or "-"]
                 for miss in misses[:MAX_MISSES]]) + more)
        sections.append("## 기록에 없는 것\n" + "\n".join(f"- {name}" for name in report["missing"]))

    if report and report.get("ending"):
        ending = report["ending"]
        sections.append("## 멈추기 직전 (기록에서 고른 줄)\n" + "\n".join(
            f"- {moment(item['ts'])} {item['who']}: {item['text']}" + (f" [원문: {item['raw']}]" if item["raw"] else "") for item in ending["lines"]))
    if commits:
        sections.append("## 바로 앞 버전에서 바뀐 것 (커밋 제목)\n" + "\n".join(f"- {text}" for text in commits))
    near = [entry for entry in history if run["started_ts"] - 60 <= entry["ts"] <= run["last_ts"] + 60]
    if near:
        sections.append("## 이 무렵 도구에서 한 일\n" + "\n".join(
            f"- {moment(entry['ts'])} {ACTION_NAMES[entry['action']]} {entry.get('mode') or ''} {'성공' if entry['ok'] else '실패: ' + str(entry['reason'])}".replace("  ", " ")
            for entry in sorted(near, key=lambda entry: entry["ts"])))
    others = [other for other in runs if other["run"] != run["run"]]
    if others:
        has_power = any(other.get("power_mode") is not None for other in others)
        has_speed = any(other.get("fps") or other.get("mean_ms") is not None for other in others)
        heading = "## 같은 보드의 다른 실행" + (" (걸린 시간은 각 실행의 마지막 약 45초)" if has_speed else "")
        headers = ["시작", "버전", *(["전원 모드"] if has_power else []), "돈 시간(초)",
                   *(["평균 ms", "느릴 때 ms", "켠 직후를 뺀 놓친 장면"] if has_speed else []), "끝"]

        def other_row(other):
            return [
                moment(other["started_ts"], "%m-%d %H:%M"),
                (other["release"] or "?").split("-", 1)[0][:7],
                *([other.get("power_mode") or "-"] if has_power else []),
                round(other["seconds"]),
                *([other["mean_ms"] if other.get("mean_ms") is not None else "-",
                   other["p99_ms"] if other.get("p99_ms") is not None else "-",
                   other["skipped_after_warmup"] if other.get("fps") or other.get("mean_ms") is not None else "-"] if has_speed else []),
                "돌고 있음" if other["live"] else other["ended"]["title"],
            ]

        sections.append(heading + "\n" + table(headers, [other_row(other) for other in others]))
    if report:
        sections.append(f"## 시간에 따른 값 ({report['point_seconds']}초마다)\n" + points_table(report))
    return hide_account("\n\n".join(sections))


def hide_account(text):
    """오류 문장에 든 경로에서 계정 이름을 지운다."""
    return re.sub(r"/home/[^/\s'\"]+", "~", text)


def installed_tools():
    return [name for name in TOOLS if shutil.which(name)]


def open_terminal(tool, run, text, raw, folder, code_hint="targets 폴더"):
    """글과 원본 기록을 파일로 두고 새 터미널에서 AI를 연다. 글은 명령줄에 넣지 않는다. 길고 따옴표가 섞여 있다.

    AI는 저장소(folder)에서 연다. 배포 대상 코드를 볼 수 있어야 한다. 글은 앱 폴더가 아니라 데이터 폴더에 둔다.
    """
    place = paths.ask()
    place.mkdir(parents=True, exist_ok=True)
    for old in place.iterdir():  # 원본 기록은 하나에 수십 MB다. 쌓이지 않게 지난 것을 지운다
        if time.time() - old.stat().st_mtime > KEEP_SECONDS:
            old.unlink()
    question, log = place / f"{run}.md", place / f"{run}.jsonl"
    question.write_text(text, encoding="utf-8")
    log.write_bytes(raw)
    prompt = (f"{question.as_posix()} 파일을 읽고 맨 위의 질문에 답해 주세요. 더 필요하면 원본 기록 {log.as_posix()}과 {code_hint}의 코드를 보세요. "
              "파일을 고치거나 보드에 접속하지 마세요.")
    allow = [ALLOW_FOLDER[tool], str(place)] if tool in ALLOW_FOLDER else []
    subprocess.Popen([shutil.which(tool), *TOOLS[tool], *allow, prompt], cwd=folder, creationflags=NEW_CONSOLE)
