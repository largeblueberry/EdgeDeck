#!/usr/bin/env python3
"""보드에 배포하고 되돌린다. 노트북에서 실행한다.

  python tools/ops/ops.py web        화면을 연다 (바탕 화면의 Jetson Ops 아이콘과 같다)
  python tools/ops/ops.py deploy     GitHub의 main을 배포한다
  python tools/ops/ops.py deploy --trial  지금 브랜치의 커밋을 시험으로 배포한다
  python tools/ops/ops.py rollback   이전 버전으로 되돌린다
  python tools/ops/ops.py status     지금 상태를 본다
  python tools/ops/ops.py start      배포된 버전을 다시 시작한다
  python tools/ops/ops.py stop       멈춘다

처음 한 번은 --board 계정@주소를 붙인다. 다음부터는 저장된 주소를 쓴다.
"""
import argparse
import gzip
import json
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from repo import REPO, app_version, changes, describe, fetch, is_newer_app, is_trial, latest, pack, read_about, read_program, trial, version_tuple  # board보다 먼저: 여기서 경로를 더한다
from board import NO_WINDOW, SSH_OPTIONS, BoardError, change_power_mode, load_address, save_address
import handoff
from analyze import analyze
from board_side import parse_lines
from ending import describe_ending
from environment import changes_text, check_engine, check_linger, check_needs, find_changes
from explain import explain_reason, explain_run, explain_state

BOARD_SIDE = Path(__file__).with_name("board_side.py")
BOARD_CHECK = REPO / "tools/board_check/board_check.py"
SSH_TRIES = 3

# board_check 항목 중 배포를 막는 것: 이대로는 돌지 못하는 것만. 팀 기준과 다른 것은 알리기만 한다
BLOCKING = ("저장 공간",)
BLOCKING_TENSORRT = ("TensorRT (Python)", "CUDA 라이브러리")  # 프로그램이 TensorRT를 쓸 때만


class Unreachable(BoardError):
    """보드가 답하지 않는다. 화면이 끊긴 시간을 잴 때 다른 오류와 구분한다."""


# --- 보드 ---

def explain_connection(error):
    """처음 쓰는 사람은 전원보다 접속 준비에서 막힌다. 고칠 곳이 다르므로 나눠서 말한다."""
    if "Host key verification failed" in error:
        return "이 보드에 처음 접속합니다. 터미널에서 'ssh 계정@주소'로 한 번 접속해 yes라고 답한 뒤 다시 열어 주세요. 전에 쓰던 주소라면 보드가 바뀐 것일 수 있습니다."
    if "Permission denied (" in error:  # 괄호가 없으면 방화벽이 막은 것이다
        return "보드가 이 노트북을 모릅니다. SSH 키를 등록해야 합니다. 방법은 tools/ops/README.md의 준비 3번에 있습니다."
    if "Connection refused" in error:
        return "보드는 켜져 있는데 SSH 접속을 받지 않습니다. 켜지는 중이면 잠시 기다리세요."
    return "보드에 연결할 수 없습니다. 보드의 전원, 같은 네트워크인지, 주소가 맞는지 확인하세요."


def ssh(address, command, stdin, timeout):
    for _ in range(SSH_TRIES):
        try:
            result = subprocess.run(["ssh", *SSH_OPTIONS, address, command], input=stdin, capture_output=True,
                                    timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise Unreachable("보드가 응답하지 않습니다.") from None
        # 노트북이 연결할 포트를 열지 못한 경우다. 보드에 닿기 전이라 다시 해도 같은 일을 두 번 하지 않는다
        if not (result.returncode == 255 and b"Bad address" in result.stderr):
            break
    if result.returncode == 255:
        error = result.stderr.decode("utf-8", "replace")
        answered = "Permission denied (" in error or "Host key verification failed" in error  # 보드에 닿았지만 들어가지 못했다
        raise (BoardError if answered else Unreachable)(explain_connection(error))
    return result


def on_board(address, *arguments, script=BOARD_SIDE, timeout=90):
    """스크립트를 보내 실행하고 JSON 결과를 받는다. 보드에 미리 설치할 것이 없다.

    보드에서 도는 것은 이 노트북의 스크립트다. 노트북마다 앱 버전이 다를 수 있어서 배포에는 앱 버전을 남기고
    robot/program.json의 min_app을 확인한다(check_app).
    """
    result = ssh(address, shlex.join(["python3", "-", *arguments]), script.read_bytes(), timeout)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise BoardError("보드에서 오류가 났습니다.\n" + result.stderr.decode("utf-8", "replace").strip()[-500:]) from None
    if "error" in data:
        raise BoardError(data["error"])
    return data


_runs = {}  # 마지막으로 읽은 실행 요약들. 실행 하나를 분석할 때 멈춘 이유와 시스템 로그를 여기서 찾는다


def read_state(address):
    """화면 한 장에 필요한 것을 모두 모은다."""
    status = on_board(address, "status", timeout=30)
    runs, history, current = status["runs"], status["history"], status["current"]
    for index, run in enumerate(runs):
        run["about"] = describe(run["release"]) if run["release"] else None
        run["live"] = status["running"] and index == 0
        if not run["live"]:
            run["ended"] = explain_run(run, history)
        _runs[run["run"]] = run
    for entry in history:
        entry["about"] = describe(entry["commit"]) if entry["commit"] else None
        if not entry["ok"]:
            entry["meaning"], entry["todo"] = explain_reason(entry["reason"])
    target = latest()
    mine = app_version()
    back = status["rollback_to"]
    # 되돌아갈 버전이 전에 왜 끝났는지. 고장으로 끝난 버전이면 화면이 미리 알린다
    warning = next((run["ended"]["title"] for run in runs
                    if not run["live"] and run["release"] == back and run["ended"]["level"] == "bad"), None)
    return {
        **explain_state(status), "running": status["running"], "power_mode": status["power_mode"], "power_modes": status["power_modes"], "jetson": status["jetson"], "current": {**describe(current), "trial": is_trial(current)} if current else None,
        "rollback_to": {**describe(back), "warning": warning} if back else None,
        "latest": target, "changes": changes(current, target["commit"]) if current and target else None,
        "runs": runs, "history": history[::-1],
        "app": {"number": mine["number"], "commit": mine["commit"]}, "newer_app": newer_app(status.get("apps", []), mine),
    }


_board = None  # 마지막으로 읽은 보드 환경. AI에게 넘길 글에 쓴다


def read_board(address, commit=None):
    """보드에 무엇이 깔려 있고 돌릴 수 있는 상태인지. 약 2초 걸려서 화면이 필요할 때만 부른다.

    commit은 배포할 버전. 없으면 배포 버튼이 보낼 버전으로 판단한다.
    """
    global _board
    program = read_program(commit or (latest() or {}).get("commit"))
    report = on_board(address, "--json", script=BOARD_CHECK, timeout=60)
    ready = on_board(address, "preflight", *([program["engine"]] if program["engine"] else []))
    tensorrt = next((item["value"] for item in report["versions"] if item["name"] == "TensorRT"), None)
    for item in report["checks"]:
        item["blocks_deploy"] = item["name"] in BLOCKING or "tensorrt" in program["needs"] and item["name"] in BLOCKING_TENSORRT
    report["checks"] += check_needs(program, report)
    if report["jetson"] and ready["engine"]:
        report["checks"].append(check_engine(ready["engine"], tensorrt))
    report["checks"].append(check_linger(ready["linger"]))
    _board = {**report, "measuring": ready["measuring"], "releases": ready["releases"], "apps": ready.get("apps", []),
              "good": ready["good"], "changes": find_changes(ready["good"], report["versions"])}
    return _board


def read_log(address, run):
    """실행 하나의 기록 전체를 gzip으로 받는다."""
    if not re.fullmatch(r"[0-9a-f-]+", run):
        raise BoardError("없는 실행 번호입니다.")
    result = ssh(address, f"nice -n 19 gzip -c ~/robot/logs/{run}/*.jsonl", None, timeout=120)
    if result.returncode != 0:
        raise BoardError("기록을 찾을 수 없습니다. 오래돼서 지워졌을 수 있습니다.")
    return result.stdout


_reports = {}  # 끝난 실행은 다시 받아 분석하지 않는다


def read_run(address, run_id):
    """실행 하나를 처음부터 끝까지 분석한 결과. 원본은 노트북으로 받아 여기서 분석한다. 추론 전에 끝났으면 None."""
    if run_id in _reports:
        return _reports[run_id]
    if run_id not in _runs:
        read_state(address)
    run = _runs.get(run_id)
    if not run:
        raise BoardError("오래돼서 지워진 실행입니다.")
    events = parse_lines(gzip.decompress(read_log(address, run_id)).decode("utf-8", errors="ignore"))
    report = analyze(events)
    if report and not run["live"] and run["ended"]["level"] == "bad":
        report["ending"] = describe_ending(run, report, events)
    if not run["live"]:
        _reports[run_id] = report
    return report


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


def terminal_command(address, windows_terminal):
    """보드에 접속한 터미널을 새 창으로 여는 명령. 사람이 쓰는 창이라 BatchMode를 넣지 않는다. 처음 보는 보드면 물어볼 수 있어야 한다.

    주소는 저장할 때 형식을 검사했다(board.save_address). -로 시작하지 않아 ssh 옵션으로 읽히지 않는다.
    """
    if windows_terminal:
        return ["wt", "new-tab", "--title", "Jetson 보드", "ssh", address]
    return ["cmd", "/k", "ssh", address]  # 접속이 끊겨도 창이 바로 닫히지 않아 이유를 읽을 수 있다


def terminal_name():
    return "Windows 터미널" if shutil.which("wt") else "명령 프롬프트"


def open_board_terminal(address):
    use_wt = bool(shutil.which("wt"))
    subprocess.Popen(terminal_command(address, use_wt), creationflags=0 if use_wt else handoff.NEW_CONSOLE)


def ask_in_terminal(address, tool, run, text):
    if tool not in handoff.installed_tools():
        raise BoardError("이 노트북에 없는 AI입니다.")
    handoff.open_terminal(tool, run, text, gzip.decompress(read_log(address, run)), REPO)


def deploy(address, say, target):
    """target은 배포할 커밋. say(문장)로 진행을 알리고, 보드의 결과 기록을 돌려준다."""
    if not target:
        raise BoardError("배포할 버전을 찾지 못했습니다. 저장소를 git clone으로 받았는지 확인하세요.")
    commit = target["commit"]
    app = app_version()
    check_app(read_program(commit).get("min_app"), app["number"])
    say("보드를 점검하는 중")
    report = read_board(address, commit)
    failed = [item for item in report["checks"] if not item["ok"]]
    for item in failed:
        if not item["blocks_deploy"]:
            say(f"참고: {item['name']}: {item['value']}. {item['fix']}")
    if report["changes"]:
        say("참고: 마지막으로 정상 배포한 뒤 바뀐 것: " + changes_text(report["changes"]))
    newer = newer_app(report["apps"], app)
    if newer:  # 화면은 누르기 전에 물었다. 명령으로 배포할 때는 여기서만 알 수 있다
        say(f"참고: 이 보드는 더 새 앱({app_label(newer, app)})으로 배포된 적이 있습니다. 앱을 업데이트하는 것이 좋습니다.")
    problems = [f"{item['name']}: {item['value']}. {item['fix']}" for item in failed if item["blocks_deploy"]]
    if report["measuring"]:
        problems.append("성능 측정이 돌고 있습니다. 끝난 뒤 다시 누르세요.")
    if problems:
        raise BoardError("점검에서 막혀 아무것도 바꾸지 않았습니다.\n" + "\n".join(problems))

    if commit not in report["releases"]:
        say(f"{commit[:7]} 버전을 보내는 중")
        receive = (f"set -e; cd ~/robot/releases; new=$(mktemp -d .new-XXXXXX); trap 'rm -rf \"$new\"' EXIT; "
                   f"tar -x -C \"$new\"; echo {commit} > \"$new/RELEASE\"; mv -T \"$new\" {commit}")
        result = ssh(address, receive, pack(commit), timeout=60)
        if result.returncode != 0:
            raise BoardError("보내지 못했습니다. 돌던 버전은 그대로입니다.\n" + result.stderr.decode("utf-8", "replace").strip())

    say("버전을 바꾸고 정상인지 확인하는 중")
    return on_board(address, "deploy", commit, json.dumps({item["name"]: item["value"] for item in report["versions"]}),
                    json.dumps({"number": app["number"], "commit": app["full"]}))


def app_label(app, mine):
    """번호가 같으면 커밋을 붙인다. "더 새 앱(0.1.0), 내 앱은 0.1.0"은 틀린 말처럼 보인다."""
    return f"{app['number']} ({app['commit'][:7]})" if app["number"] == mine["number"] else app["number"]


def check_app(min_app, mine):
    """로봇 코드가 더 새 앱을 요구하면 배포하지 않는다(robot/program.json의 min_app).

    배포 과정(board_side.py)은 이 노트북의 것이 보드에서 돈다. 배포 방식이 바뀐 로봇 코드를 오래된 앱이 올리면
    새 검사가 빠지거나 보드가 어중간하게 남는다. 멈추기, 되돌리기, 다시 시작은 이 검사를 거치지 않는다.
    """
    if not min_app:
        return
    have = version_tuple(mine)
    if not have or have < version_tuple(min_app):
        raise BoardError(f"이 로봇 코드는 앱 {min_app} 이상이 필요합니다. 내 앱은 {mine}입니다.\n"
                         "설정에서 새 버전을 받은 뒤 다시 배포하세요. 보드는 바꾸지 않았습니다.")


def newer_app(apps, mine):
    """이 보드에 정상 배포한 앱(board_side.deployed_apps, 오래된 것부터) 중 내 것보다 새것.

    여럿이면 번호가 가장 높은 것, 번호가 같으면 나중에 배포한 것. 마지막 한 줄만 보면 누군가 오래된 앱으로
    배포했을 때 알림이 사라진다. 15초마다 부르므로 커밋마다 git을 한 번만 띄운다.
    """
    unique = list({app.get("commit"): app for app in apps}.values())
    newer = [(index, app) for index, app in enumerate(unique) if is_newer_app(app, mine)]
    found = max(newer, key=lambda item: (version_tuple(item[1].get("number")) or (), item[0]), default=(None, None))[1]
    return found and {"number": found.get("number"), "commit": str(found.get("commit"))[:7]}


def act(address, action, say, seen=None):
    """seen은 사람이 화면에서 보고 누른 커밋. 그사이 main이 바뀌었으면 보지 않은 것을 배포하지 않는다."""
    if action == "deploy":
        say("GitHub에서 main을 확인하는 중")
        if not fetch():
            say("참고: GitHub에 연결하지 못해 마지막으로 받은 main을 배포합니다.")
        target = latest()
        if target and seen and target["commit"] != seen:
            raise BoardError("누르는 사이에 main이 바뀌어 배포하지 않았습니다.\n"
                             f"새 버전은 {target['commit'][:7]} {target['subject']}입니다. 내용을 확인하고 다시 누르세요.")
        return deploy(address, say, target)
    say({"rollback": "이전 버전으로 되돌리는 중", "start": "다시 시작하는 중", "stop": "멈추는 중"}[action])
    return on_board(address, action)


def change_mode(address, mode, password, say):
    """전원 모드를 바꾸고, 돌던 프로그램은 새 모드로 다시 시작한다. 비밀번호는 저장하지도 기록하지도 않는다."""
    if not re.fullmatch(r"\w+", mode):  # 이 보드에 있는 모드인지는 바꾸기 직전에 보드에서 확인한다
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
    for label, about in (("지금 버전", state["current"]), ("되돌아갈 버전", state["rollback_to"]), ("배포할 버전(main)", state["latest"])):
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
    parser.add_argument("--trial", action="store_true", help="deploy와 함께: main 대신 지금 브랜치의 커밋을 배포한다. 자기 보드에서 시험할 때만 쓴다")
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
        if args.command == "deploy":
            if not args.trial and not fetch():
                print("GitHub에 연결하지 못해 마지막으로 받은 main을 배포합니다.")
            entry = deploy(address, print, trial() if args.trial else latest())
        else:
            entry = act(address, args.command, print)
        print(summarize(entry))
        return 0 if entry["ok"] else 1
    except BoardError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
