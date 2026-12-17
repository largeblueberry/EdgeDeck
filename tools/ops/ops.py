#!/usr/bin/env python3
"""보드에 배포하고 되돌린다. 노트북에서 실행한다.

  python tools/ops/ops.py web        화면을 연다 (바탕 화면의 Jetson Ops 아이콘과 같다)
  python tools/ops/ops.py deploy     최신 커밋을 배포한다
  python tools/ops/ops.py rollback   이전 버전으로 되돌린다
  python tools/ops/ops.py status     지금 상태를 본다
  python tools/ops/ops.py start      배포된 버전을 다시 시작한다
  python tools/ops/ops.py stop       멈춘다

처음 한 번은 --board 계정@주소를 붙인다. 다음부터는 저장된 주소를 쓴다.
"""
import argparse
import functools
import gzip
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tools/bench_app"))  # 주소 저장을 실험 앱과 같이 쓴다

from board import NO_WINDOW, POWER_MODES, SSH_OPTIONS, BoardError, change_power_mode, load_address, save_address
import handoff
from analyze import analyze
from board_side import parse_lines
from explain import explain_reason, explain_run, explain_state

BOARD_SIDE = Path(__file__).with_name("board_side.py")
BOARD_CHECK = REPO / "tools/board_check/board_check.py"
DEPLOYED = "robot"  # 이 폴더만 보드로 간다
SSH_TRIES = 3

# board_check 항목 중 배포를 막는 것. 나머지는 알리기만 한다
BLOCKING = ("L4T 버전", "TensorRT (Python)", "CUDA 라이브러리", "저장 공간")


# --- Git ---

def git(*arguments, binary=False):
    result = subprocess.run(["git", "-C", str(REPO), *arguments], capture_output=True, creationflags=NO_WINDOW)
    if result.returncode != 0:
        raise BoardError("Git 오류: " + result.stderr.decode("utf-8", "replace").strip())
    return result.stdout if binary else result.stdout.decode("utf-8", "replace").strip()


@functools.lru_cache(maxsize=None)  # 커밋의 제목은 바뀌지 않는다
def describe(commit):
    """커밋의 제목과 만든 사람. 이 노트북에 없는 커밋이면 그렇다고 알린다."""
    try:
        subject, author, date = git("log", "-1", "--format=%s%x00%an%x00%cI", commit, "--").split("\0")
    except BoardError:
        return {"commit": commit, "subject": "(이 노트북에 없는 커밋)", "author": "", "date": ""}
    return {"commit": commit, "subject": subject, "author": author, "date": date}


@functools.lru_cache(maxsize=None)
def changes(old, new):
    """보드로 가는 폴더만 비교한다. (내용이 같은지, 새로 들어가는 커밋, 빠지는 커밋)"""
    def subjects(range_):
        return [f"{line[:7]} {line[8:]}" for line in git("log", "--format=%h %s", "--abbrev=7", range_, "--", DEPLOYED).splitlines()]
    try:
        same = git("rev-parse", f"{old}:{DEPLOYED}") == git("rev-parse", f"{new}:{DEPLOYED}")
        return {"same": same, "added": subjects(f"{old}..{new}"), "removed": subjects(f"{new}..{old}")}
    except BoardError:  # 다른 사람이 배포한, 이 노트북에 없는 커밋
        return {"same": False, "added": None, "removed": None}


def latest():
    """배포할 커밋과, 커밋하지 않아서 배포를 막는 파일."""
    uncommitted = git("-c", "core.quotePath=false", "status", "--porcelain", "--", DEPLOYED).splitlines()
    return {**describe(git("rev-parse", "--short=10", "HEAD")), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "uncommitted": [line.split(maxsplit=1)[1] for line in uncommitted]}


# --- 보드 ---

def explain_connection(error):
    """처음 쓰는 사람은 전원보다 접속 준비에서 막힌다. 고칠 곳이 다르므로 나눠서 말한다."""
    if "Host key verification failed" in error:
        return "이 보드에 처음 접속합니다. 터미널에서 'ssh 계정@주소'로 한 번 접속해 yes라고 답한 뒤 다시 열어 주세요. 전에 쓰던 주소라면 보드가 바뀐 것일 수 있습니다."
    if "Permission denied" in error:
        return "보드가 이 노트북을 모릅니다. SSH 키를 등록해야 합니다. 방법은 tools/ops/README.md의 준비 3번에 있습니다."
    return "보드에 연결할 수 없습니다. 보드의 전원, 같은 네트워크인지, 주소가 맞는지 확인하세요."


def ssh(address, command, stdin, timeout):
    for _ in range(SSH_TRIES):
        try:
            result = subprocess.run(["ssh", *SSH_OPTIONS, address, command], input=stdin, capture_output=True,
                                    timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise BoardError("보드가 응답하지 않습니다.") from None
        # 노트북이 연결할 포트를 열지 못한 경우다. 보드에 닿기 전이라 다시 해도 같은 일을 두 번 하지 않는다
        if not (result.returncode == 255 and b"Bad address" in result.stderr):
            break
    if result.returncode == 255:
        raise BoardError(explain_connection(result.stderr.decode("utf-8", "replace")))
    return result


def on_board(address, *arguments, script=BOARD_SIDE, timeout=90):
    """스크립트를 보내 실행하고 JSON 결과를 받는다. 보드에 미리 설치할 것이 없고 버전이 어긋나지 않는다."""
    result = ssh(address, " ".join(["python3", "-", *arguments]), script.read_bytes(), timeout)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise BoardError("보드에서 오류가 났습니다.\n" + result.stderr.decode("utf-8", "replace").strip()[-500:]) from None
    if "error" in data:
        raise BoardError(data["error"])
    return data


def read_state(address):
    """화면 한 장에 필요한 것을 모두 모은다."""
    status = on_board(address, "status", timeout=30)
    runs, history, current = status["runs"], status["history"], status["current"]
    for index, run in enumerate(runs):
        run["about"] = describe(run["release"]) if run["release"] else None
        run["live"] = status["running"] and index == 0
        if not run["live"]:
            run["ended"] = explain_run(run, history)
    for entry in history:
        entry["about"] = describe(entry["commit"]) if entry["commit"] else None
        if not entry["ok"]:
            entry["meaning"], entry["todo"] = explain_reason(entry["reason"])
    target = latest()
    back = status["rollback_to"]
    # 되돌아갈 버전이 전에 왜 끝났는지. 고장으로 끝난 버전이면 화면이 미리 알린다
    warning = next((run["ended"]["title"] for run in runs
                    if not run["live"] and run["release"] == back and run["ended"]["level"] == "bad"), None)
    return {
        **explain_state(status), "running": status["running"], "power_mode": status["power_mode"], "current": describe(current) if current else None,
        "rollback_to": {**describe(back), "warning": warning} if back else None,
        "latest": target, "changes": changes(current, target["commit"]) if current else None,
        "runs": runs, "history": history[::-1],
    }


_board = None  # 마지막으로 읽은 보드 환경. AI에게 넘길 글에 쓴다


def read_board(address):
    """보드에 무엇이 깔려 있고 팀 기준과 같은지. 약 1.5초 걸려서 화면이 필요할 때만 부른다."""
    global _board
    report = on_board(address, "--json", script=BOARD_CHECK, timeout=60)
    for item in report["checks"]:
        item["blocks_deploy"] = item["name"] in BLOCKING
    _board = report
    return report


def read_log(address, run):
    """실행 하나의 기록 전체를 gzip으로 받는다."""
    if not re.fullmatch(r"[0-9a-f-]+", run):
        raise BoardError("없는 실행 번호입니다.")
    result = ssh(address, f"nice -n 19 gzip -c ~/robot/logs/{run}/infer.jsonl", None, timeout=120)
    if result.returncode != 0:
        raise BoardError("기록을 찾을 수 없습니다. 오래돼서 지워졌을 수 있습니다.")
    return result.stdout


_reports = {}  # 끝난 실행은 다시 받아 분석하지 않는다


def read_run(address, run):
    """실행 하나를 처음부터 끝까지 분석한 결과. 원본은 노트북으로 받아 여기서 분석한다. 추론 전에 끝났으면 None."""
    if run in _reports:
        return _reports[run]
    events = parse_lines(gzip.decompress(read_log(address, run)).decode("utf-8", errors="ignore"))
    report = analyze(events)
    if events and events[-1]["event"] in ("stop", "error"):
        _reports[run] = report
    return report


def read_about(release):
    """그 버전의 프로그램 설명. 지금 것을 쓰면 예전 실행을 잘못 설명한다."""
    try:
        return git("show", f"{release}:{DEPLOYED}/ABOUT.md") if release else None
    except BoardError:  # 설명을 쓰기 전의 버전이거나 이 노트북에 없는 커밋
        return None


def prepare_question(address, run_id):
    """실행 하나를 AI에게 물어볼 글. 화면이 보여 준 뒤 사람이 복사하거나 터미널로 넘긴다."""
    state = read_state(address)
    runs = state["runs"]
    index = next((i for i, run in enumerate(runs) if run["run"] == run_id), None)
    if index is None:
        raise BoardError("오래돼서 지워진 실행입니다.")
    run, report = runs[index], read_run(address, run_id)
    before = next((other["release"] for other in runs[index + 1:] if other["release"] not in (None, run["release"])), None)
    commits = changes(before, run["release"])["added"] if before and run["release"] else None
    text = handoff.build(run, report, runs, state["history"], _board or read_board(address), commits,
                         read_about(run["release"]))
    return {"question": handoff.suggest_question(run, report), "text": text, "tools": handoff.installed_tools()}


def ask_in_terminal(address, tool, run, text):
    if tool not in handoff.installed_tools():
        raise BoardError("이 노트북에 없는 AI입니다.")
    handoff.open_terminal(tool, run, text, gzip.decompress(read_log(address, run)), REPO)


def deploy(address, say):
    """say(문장)로 진행을 알린다. 보드의 결과 기록을 돌려준다."""
    target = latest()
    commit = target["commit"]
    if target["uncommitted"]:
        raise BoardError("커밋하지 않은 파일이 있어 배포하지 않았습니다: " + ", ".join(target["uncommitted"]))

    say("보드를 점검하는 중")
    report = on_board(address, "--json", script=BOARD_CHECK)
    failed = [item for item in report["checks"] if not item["ok"]]
    for item in failed:
        if item["name"] not in BLOCKING:
            say(f"참고: 기준과 다름 - {item['name']}: {item['value']}")
    ready = on_board(address, "preflight")
    problems = [f"{item['name']}: {item['value']}" for item in failed if item["name"] in BLOCKING] + ready["problems"]
    if problems:
        raise BoardError("점검에서 막혀 아무것도 바꾸지 않았습니다.\n" + "\n".join(problems))

    if commit not in ready["releases"]:
        say(f"{commit[:7]} 버전을 보내는 중")
        # autocrlf가 켜져 있으면 묶을 때 줄 끝이 윈도우 방식으로 바뀐다
        archive = git("-c", "core.autocrlf=false", "archive", "--format=tar", commit, DEPLOYED, binary=True)
        receive = (f"set -e; cd ~/robot/releases; new=$(mktemp -d .new-XXXXXX); trap 'rm -rf \"$new\"' EXIT; "
                   f"tar -x -C \"$new\"; echo {commit} > \"$new/RELEASE\"; mv -T \"$new\" {commit}")
        result = ssh(address, receive, archive, timeout=60)
        if result.returncode != 0:
            raise BoardError("보내지 못했습니다. 돌던 버전은 그대로입니다.\n" + result.stderr.decode("utf-8", "replace").strip())

    say("버전을 바꾸고 정상인지 확인하는 중")
    return on_board(address, "deploy", commit)


def act(address, action, say):
    if action == "deploy":
        return deploy(address, say)
    say({"rollback": "이전 버전으로 되돌리는 중", "start": "다시 시작하는 중", "stop": "멈추는 중"}[action])
    return on_board(address, action)


def change_mode(address, mode, password, say):
    """전원 모드를 바꾸고, 돌던 프로그램은 새 모드로 다시 시작한다. 비밀번호는 저장하지도 기록하지도 않는다."""
    if mode not in POWER_MODES:
        raise BoardError("바꿀 수 없는 전원 모드입니다.")
    say(f"전원 모드를 {mode}로 바꾸는 중")
    change_power_mode(address, mode, password)
    say("프로그램이 돌고 있었으면 다시 시작하는 중")
    try:
        return on_board(address, "mode", mode)
    except BoardError as error:
        raise BoardError(f"전원 모드는 {mode}로 바꿨지만 프로그램을 다시 시작하지 못했습니다. "
                         f"상태 화면에서 멈췄다가 다시 시작하세요.\n{error}") from None


def summarize(entry):
    """결과 기록을 한 문단으로 바꾼다."""
    commit = (entry["commit"] or "")[:7]
    if entry["action"] == "mode" and entry["ok"]:
        return f"전원 모드를 {entry['mode']}로 바꿨습니다. " + (
            "프로그램도 다시 시작했습니다." if commit else "프로그램은 멈춰 있던 그대로입니다.")
    if entry["ok"]:
        return {"deploy": f"{commit} 배포를 마쳤습니다.", "rollback": f"{commit} 버전으로 되돌렸습니다.",
                "start": f"{commit} 버전을 다시 시작했습니다.", "stop": "멈췄습니다."}[entry["action"]]
    meaning, todo = explain_reason(entry["reason"])
    after = f"이전 버전 {entry['restored'][:7]}(으)로 돌아왔습니다." if entry["restored"] else "프로그램은 멈춰 있습니다."
    changed = f"전원 모드는 {entry['mode']}로 바꿨습니다. " if entry["action"] == "mode" else ""
    return f"{changed}{commit} 버전이 정상으로 켜지지 않았습니다. {after}\n{meaning} {todo}\n원문: {entry['reason']}"


def print_state(state):
    print(state["title"])
    for text in (state["detail"], state["action"] and "할 일: " + state["action"]):
        if text:
            print("  " + text)
    for check in state["health"]:
        print(f"  {'·' if check['ok'] is None else '✔' if check['ok'] else '✘'} {check['name']}: {check['value']}  {check['meaning']}")
    for label, about in (("지금 버전", state["current"]), ("되돌아갈 버전", state["rollback_to"]), ("최신 커밋", state["latest"])):
        print(f"  {label}: " + (f"{about['commit'][:7]} {about['subject']}" if about else "없음"))
    print("지난 실행")
    for run in state["runs"]:
        ended = run.get("ended")
        text = "지금 돌고 있음" if run["live"] else ended["title"]
        print(f"  {datetime.fromtimestamp(run['started_ts']):%m-%d %H:%M}  {(run['release'] or '?')[:7]}  {run['seconds']:.0f}초  {text}")


def main():
    parser = argparse.ArgumentParser(description="보드에 배포하고 되돌린다")
    parser.add_argument("command", choices=["web", "deploy", "rollback", "status", "start", "stop"])
    parser.add_argument("--board", help="계정@주소. 한 번 적으면 저장한다")
    parser.add_argument("--port", type=int, default=8091, help="화면을 열 포트")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.board:
            save_address(args.board)
        address = load_address()
        if not address:
            raise BoardError("보드 주소가 없습니다. --board 계정@주소를 붙여 주세요.")
        if args.command == "web":
            from web import serve
            serve(address, args.port)
            return 0
        if args.command == "status":
            print_state(read_state(address))
            return 0
        entry = act(address, args.command, print)
        print(summarize(entry))
        return 0 if entry["ok"] else 1
    except BoardError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
