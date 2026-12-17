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
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tools/bench_app"))  # 주소 저장을 실험 앱과 같이 쓴다

from board import NO_WINDOW, SSH_OPTIONS, BoardError, load_address, save_address
from explain import explain_reason, explain_speed, explain_state

BOARD_SIDE = Path(__file__).with_name("board_side.py")
BOARD_CHECK = REPO / "tools/board_check/board_check.py"
DEPLOYED = "robot"  # 이 폴더만 보드로 간다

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


def latest():
    """배포할 커밋과, 커밋하지 않아서 배포를 막는 파일."""
    uncommitted = git("-c", "core.quotePath=false", "status", "--porcelain", "--", DEPLOYED).splitlines()
    return {**describe(git("rev-parse", "--short=10", "HEAD")), "uncommitted": [line.split(maxsplit=1)[1] for line in uncommitted]}


# --- 보드 ---

def ssh(address, command, stdin, timeout):
    try:
        result = subprocess.run(["ssh", *SSH_OPTIONS, address, command], input=stdin, capture_output=True,
                                timeout=timeout, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise BoardError("보드가 응답하지 않습니다.") from None
    if result.returncode == 255:
        raise BoardError("보드에 연결할 수 없습니다. 전원과 네트워크를 확인하세요.")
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
    status = on_board(address, "status", timeout=20)
    level, title, detail, action = explain_state(status)
    for entry in status["history"]:
        entry["about"] = describe(entry["commit"]) if entry["commit"] else None
        if not entry["ok"]:
            entry["meaning"], entry["todo"] = explain_reason(entry["reason"])
    return {
        "level": level, "title": title, "detail": detail, "action": action, "speed": explain_speed(status["run"]),
        "current": describe(status["current"]) if status["current"] else None,
        "rollback_to": describe(status["rollback_to"]) if status["rollback_to"] else None,
        "latest": latest(), "running": status["running"], "run": status["run"], "history": status["history"][::-1],
    }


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


def summarize(entry):
    """결과 기록을 한 문단으로 바꾼다."""
    commit = (entry["commit"] or "")[:7]
    if entry["ok"]:
        return {"deploy": f"{commit} 배포를 마쳤습니다.", "rollback": f"{commit} 버전으로 되돌렸습니다.",
                "start": f"{commit} 버전을 다시 시작했습니다.", "stop": "멈췄습니다."}[entry["action"]]
    meaning, todo = explain_reason(entry["reason"])
    after = f"이전 버전 {entry['restored'][:7]}(으)로 돌아왔습니다." if entry["restored"] else "프로그램은 멈춰 있습니다."
    return f"{commit} 버전이 정상으로 켜지지 않았습니다. {after}\n{meaning} {todo}\n원문: {entry['reason']}"


def print_state(state):
    print(state["title"])
    for text in (state["detail"], state["action"] and "할 일: " + state["action"], state["running"] and state["speed"]):
        if text:
            print("  " + text)
    for label, about in (("지금 버전", state["current"]), ("되돌아갈 버전", state["rollback_to"]), ("최신 커밋", state["latest"])):
        print(f"  {label}: " + (f"{about['commit'][:7]} {about['subject']}" if about else "없음"))
    for entry in state["history"][:5]:
        print(f"  {datetime.fromtimestamp(entry['ts']):%m-%d %H:%M}  {summarize(entry).splitlines()[0]}")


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
