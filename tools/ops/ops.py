#!/usr/bin/env python3
"""보드에 배포하고 되돌린다. 노트북에서 실행한다.

  python tools/ops/ops.py web        화면을 연다 (바탕 화면의 EdgeDeck 아이콘과 같다)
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
import socket
import sys
from datetime import datetime

import handoff
from analyze import analyze
from board_side import parse_lines
from boards import Board, SshBoard, terminal_name  # noqa: F401  terminal_name은 web이 쓴다
from ending import describe_ending
from environment import changes_text, check_engine, check_linger, check_logs, check_needs, find_changes, plain_fix
from errors import BoardError, Unreachable  # noqa: F401  화면과 명령줄이 여기서 가져간다
from explain import explain_now, explain_reason, explain_run, explain_state
from repo import app_version, describe as repo_describe, git, is_newer_app, version_tuple
from sources import (BrokenSource, BuiltinTarget, DeploySource, effective_source_id,
                     find_cached_repo_for_source, parse_release_id, resolve_source_label, source_from_config)
from store import get_source, load_address, save_address

# board_check 항목 중 배포를 막는 것: 이대로는 돌지 못하는 것만. 팀 기준과 다른 것은 알리기만 한다
BLOCKING = ("저장 공간",)
BLOCKING_TENSORRT = ("TensorRT (Python)", "CUDA 라이브러리")  # 프로그램이 TensorRT를 쓸 때만


class Ops:
    """보드 하나에 대한 일. 화면과 명령줄이 쓴다.

    보드는 Board 인터페이스로 받는다(진짜 보드든 예시 보드든 같다). 보드 하나에 딸린 캐시도 여기 있다.
    보드를 바꾸면 새 Ops를 만든다(session.Session). 그러면 캐시가 섞이지 않는다.
    """

    def __init__(self, board: Board, source: DeploySource = None):
        self.board = board
        self.source = source or BuiltinTarget()
        self._runs = {}     # 마지막으로 읽은 실행 요약들. 실행 하나를 분석할 때 멈춘 이유와 시스템 로그를 여기서 찾는다
        self._report = None  # 마지막으로 읽은 보드 환경. AI에게 넘길 글에 쓴다
        self._analyzed = {}  # 끝난 실행은 다시 받아 분석하지 않는다

    def _describe_release(self, release_id):
        """보드의 릴리스 식별자를 순수 커밋과 대상으로 나눠 Git에 묻는다."""
        commit, source_id = parse_release_id(release_id)
        if not commit:
            return None
        eff_source = effective_source_id(source_id)
        source_label = self.source.label if eff_source == self.source.id else resolve_source_label(eff_source)
        info = self.source.describe(commit)
        if info.get("subject") == "(이 노트북에 없는 커밋)" and eff_source != self.source.id:
            other_repo = find_cached_repo_for_source(eff_source)
            if other_repo is not None and other_repo != self.source.root:
                info = repo_describe(commit, folder=other_repo)
        return {**info, "release_id": release_id, "source": eff_source, "source_label": source_label, "legacy": source_id is None}

    def refresh_source(self):
        """외부 저장소일 때만 원격 브랜치를 새로 받는다. 내부 대상은 /api/update가 같은 저장소를 받는다."""
        source = self.source
        if not getattr(source, "is_external", False):
            return {"fetched": False, "external": False, "checked": None}
        ok = source.fetch()
        err = getattr(source, "last_error", None)
        kind = getattr(source, "last_error_kind", None)
        return {"fetched": ok, "external": True, "checked": ok, "latest": source.latest(),
                **({"error": err, "error_kind": kind} if not ok and isinstance(err, str) and err else {})}

    def read_brief(self):
        """보드 현황 카드 한 장의 상태. 상세 화면과 같은 explain_state로 판정해 기준이 어긋나지 않는다."""
        raw = self.board.call("brief", timeout=10)
        judged = explain_state(raw)
        return {
            "address": self.board.name,
            "current": self._describe_release(raw["current"]) if raw.get("current") else None,
            "running": bool(raw.get("running")),
            "jetson": raw.get("jetson"),
            "level": judged["level"],
            "summary": judged["title"],
            "reachable": True,
            "detail": judged["detail"],
            "demo": self.board.demo,
        }

    def read_state(self):
        """화면 한 장에 필요한 것을 모두 모은다."""
        status = self.board.call("status", timeout=30)
        runs, history, current = status["runs"], status["history"], status["current"]
        for index, run in enumerate(runs):
            run["about"] = self._describe_release(run["release"]) if run["release"] else None
            run["latest"] = index == 0 and not status.get("unreadable")  # 최신 기록을 못 읽었으면 맨 앞은 그 이전 실행이다
            run["live"] = status["running"] and run["latest"]
            if not run["live"]:
                run["ended"] = explain_run(run, history)
            self._runs[run["run"]] = run
        for entry in history:
            entry["about"] = self._describe_release(entry["commit"]) if entry["commit"] else None
            if not entry["ok"]:
                entry["meaning"], entry["todo"] = explain_reason(entry["reason"])
        target = self.source.latest()
        mine = app_version()
        back = status["rollback_to"]
        # 되돌아갈 버전이 전에 왜 끝났는지. 고장으로 끝난 버전이면 화면이 미리 알린다
        warning = next((run["ended"]["title"] for run in runs
                        if not run["live"] and run["release"] == back and run["ended"]["level"] == "bad"), None)
        return {
            **explain_state(status), "running": status["running"], "power_mode": status["power_mode"], "power_modes": status["power_modes"], "jetson": status["jetson"],
            "current": {**self._describe_release(current), "trial": self.source.is_trial(current)} if current else None,
            "rollback_to": {**self._describe_release(back), "warning": warning} if back else None,
            "latest": target, "changes": self.source.changes(current, target["commit"]) if current and target else None,
            "source": self.source.describe_config(),
            "runs": runs, "history": history[::-1],
            "app": {"number": mine["number"], "commit": mine["commit"]}, "newer_app": newer_app(status.get("apps", []), mine),
            "demo": self.board.demo,
        }

    def read_board(self, commit=None, source=None):
        """보드에 무엇이 깔려 있고 돌릴 수 있는 상태인지. 약 2초 걸려서 화면이 필요할 때만 부른다.

        commit은 배포할 버전. 없으면 배포 버튼이 보낼 버전으로 판단한다.
        """
        source = source or self.source
        program = source.read_program(commit or (source.latest() or {}).get("commit"))
        report = self.board.check()
        ready = self.board.call("preflight", *([program["engine"]] if program["engine"] else []))
        tensorrt = next((item["value"] for item in report["versions"] if item["name"] == "TensorRT"), None)
        for item in report["checks"]:
            item["blocks_deploy"] = item["name"] in BLOCKING or "tensorrt" in program["needs"] and item["name"] in BLOCKING_TENSORRT
        report["checks"] += check_needs(program, report)
        if report["jetson"] and ready["engine"]:
            report["checks"].append(check_engine(ready["engine"], tensorrt))
        report["checks"].append(check_linger(ready["linger"]))
        report["checks"] += check_logs(ready.get("keeps_logs"))
        report["now"] = explain_now(report["infos"], report["checks"], report["jetson"])
        self._report = {**report, "measuring": ready["measuring"], "releases": ready["releases"], "apps": ready.get("apps", []),
                        "good": ready["good"], "changes": find_changes(ready["good"], report["versions"])}
        return self._report

    def check_camera(self):
        return self.board.check_camera()

    def read_log(self, run):
        """실행 하나의 기록 전체를 gzip으로 받는다."""
        return self.board.read_log(run)

    def delete_run(self, run_id):
        """끝난 실행 기록을 보드에서 지운다. 가장 최근 실행은 보드가 거절한다."""
        if not re.fullmatch(r"[0-9a-f-]+", run_id):
            raise BoardError("없는 실행 번호입니다.")
        result = self.board.call("delete-run", run_id, who_am_i(), timeout=30)
        self._runs.pop(run_id, None)
        self._analyzed.pop(run_id, None)
        return result

    def read_run(self, run_id):
        """실행 하나를 처음부터 끝까지 분석한 결과. 원본은 노트북으로 받아 여기서 분석한다. 추론 전에 끝났으면 None."""
        if run_id in self._analyzed:
            return self._analyzed[run_id]
        if run_id not in self._runs:
            self.read_state()
        run = self._runs.get(run_id)
        if not run:
            raise BoardError("오래돼서 지워진 실행입니다.")
        events = parse_lines(gzip.decompress(self.read_log(run_id)).decode("utf-8", errors="ignore"))
        report = analyze(events)
        if report and not run["live"] and run["ended"]["level"] == "bad":
            report["ending"] = describe_ending(run, report, events)
        if not run["live"]:
            self._analyzed[run_id] = report
        return report

    def prepare_question(self, run_id):
        """실행 하나를 AI에게 물어볼 글. 화면이 보여 준 뒤 사람이 복사하거나 터미널로 넘긴다."""
        state = self.read_state()
        runs = state["runs"]
        index = next((i for i, run in enumerate(runs) if run["run"] == run_id), None)
        if index is None:
            raise BoardError("오래돼서 지워진 실행입니다.")
        run, report = runs[index], self.read_run(run_id)
        before = next((other["release"] for other in runs[index + 1:] if other["release"] not in (None, run["release"])), None)
        commits = self.source.changes(before, run["release"])["added"] if before and run["release"] else None
        text = handoff.build(run, report, runs, state["history"], self._report or self.read_board(), commits,
                             self.source.read_about(run["release"]))
        return {"question": handoff.suggest_question(run, report), "text": text, "tools": handoff.installed_tools()}

    def ask_in_terminal(self, tool, run, text):
        if tool not in handoff.installed_tools():
            raise BoardError("이 노트북에 없는 AI입니다.")
        code_hint = ", ".join(self.source.paths) if self.source.paths else "targets 폴더"
        handoff.open_terminal(tool, run, text, gzip.decompress(self.read_log(run)), self.source.root, code_hint=code_hint)

    def open_terminal(self):
        self.board.open_terminal()

    def open_editor(self):
        self.board.open_editor()

    def deploy(self, say, target, source=None):
        """target은 배포할 커밋. say(문장)로 진행을 알리고, 보드의 결과 기록을 돌려준다."""
        source = source or self.source  # 배포 도중 다른 요청이 대상을 바꿔도 같은 대상으로 끝까지 진행한다
        if isinstance(source, BrokenSource):
            raise BoardError(source.reason)
        if not target:
            raise BoardError("배포할 버전을 찾지 못했습니다. 저장소 연결과 브랜치 설정을 확인하세요.")
        commit = target["commit"]
        release_id = source.release_id(commit)
        app = app_version()
        check_app(source.read_program(commit).get("min_app"), app["number"])
        say("보드를 점검하는 중")
        report = self.read_board(commit, source=source)
        failed = [item for item in report["checks"] if not item["ok"]]
        for item in failed:
            if not item["blocks_deploy"]:
                say(f"참고: {item['name']}: {item['value']}. {plain_fix(item['fix'])}")
        if report["changes"]:
            say("참고: 마지막으로 정상 배포한 뒤 바뀐 것: " + changes_text(report["changes"]))
        newer = newer_app(report["apps"], app)
        if newer:  # 화면은 누르기 전에 물었다. 명령으로 배포할 때는 여기서만 알 수 있다
            say(f"참고: 이 보드는 더 새 앱({app_label(newer, app)})으로 배포된 적이 있습니다. 앱을 업데이트하는 것이 좋습니다.")
        problems = [f"{item['name']}: {item['value']}. {plain_fix(item['fix'])}" for item in failed if item["blocks_deploy"]]
        if report["measuring"]:
            problems.append("성능 측정이 돌고 있습니다. 끝난 뒤 다시 누르세요.")
        if problems:
            raise BoardError("점검에서 막혀 아무것도 바꾸지 않았습니다.\n" + "\n".join(problems))

        if release_id not in report["releases"]:
            say(f"{commit[:7]} 버전을 보내는 중")
            self.board.send_release(release_id, source.pack(commit))

        say("버전을 바꾸고 정상인지 확인하는 중")
        return self.board.call("deploy", release_id, json.dumps({item["name"]: item["value"] for item in report["versions"]}),
                               json.dumps({"number": app["number"], "commit": app["full"]}))

    def act(self, action, say, seen=None, seen_source=None):
        """seen과 seen_source는 사람이 화면에서 보고 누른 커밋과 대상. 그사이 브랜치나 대상이 바뀌었으면 배포하지 않는다."""
        if action == "deploy":
            source = self.source
            if isinstance(source, BrokenSource):
                raise BoardError(source.reason)
            if seen_source and seen_source != source.id:
                raise BoardError("누르는 사이에 배포 대상이 바뀌어 배포하지 않았습니다.\n"
                                 f"지금 대상은 {source.label}입니다. 내용을 확인하고 다시 누르세요.")
            branch = source.branch if isinstance(getattr(source, "branch", None), str) and source.branch else "main"
            remote = source.remote_label if isinstance(getattr(source, "remote_label", None), str) and source.remote_label else "GitHub"
            say(f"{remote}에서 {branch} 브랜치를 확인하는 중")
            if not source.fetch():
                err_kind = getattr(source, "last_error_kind", None)
                err_msg = getattr(source, "last_error", None)
                if err_kind not in (None, "network") and isinstance(err_msg, str) and err_msg:
                    raise BoardError(err_msg)
                say(f"참고: {remote}에 연결하지 못해 마지막으로 받은 {branch} 브랜치를 배포합니다.")
            target = source.latest()
            if target and seen and target["commit"] != seen:
                raise BoardError(f"누르는 사이에 {branch} 브랜치가 바뀌어 배포하지 않았습니다.\n"
                                 f"새 버전은 {target['commit'][:7]} {target['subject']}입니다. 내용을 확인하고 다시 누르세요.")
            return self.deploy(say, target, source=source)
        say({"rollback": "이전 버전으로 되돌리는 중", "start": "다시 시작하는 중", "stop": "멈추는 중"}[action])
        return self.board.call(action)

    def change_mode(self, mode, password, say):
        """전원 모드를 바꾸고, 돌던 프로그램은 새 모드로 다시 시작한다. 비밀번호는 저장하지도 기록하지도 않는다."""
        if not re.fullmatch(r"\w+", mode):  # 이 보드에 있는 모드인지는 바꾸기 직전에 보드에서 확인한다
            raise BoardError("바꿀 수 없는 전원 모드입니다.")
        say(f"전원 모드를 {mode}로 바꾸는 중")
        self.board.change_power_mode(mode, password)
        say("프로그램이 돌고 있었으면 다시 시작하는 중")
        try:
            return self.board.call("mode", mode)
        except BoardError as error:
            raise BoardError(f"전원 모드는 {mode}로 바꿨지만 프로그램을 다시 시작하지 못했습니다. "
                             f"상태 화면에서 멈췄다가 다시 시작하세요.\n{error}") from None


def who_am_i():
    """삭제 기록에 남길 작업자 이름. Git 설정 이름이 없으면 노트북 이름을 쓴다."""
    try:
        name = git("config", "user.name").strip()
        if name:
            return name[:80]
    except BoardError:
        pass
    return socket.gethostname()[:80]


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


def summarize(entry):
    """결과 기록을 한 문단으로 바꾼다."""
    commit_id, _ = parse_release_id(entry["commit"])
    restored_id, _ = parse_release_id(entry.get("restored"))
    commit = (commit_id or "")[:7]
    if entry["action"] == "mode" and entry["ok"]:
        return f"전원 모드를 {entry['mode']}로 바꿨습니다. " + (
            "프로그램도 다시 시작했습니다." if commit else "프로그램은 멈춰 있던 그대로입니다.")
    if entry["ok"]:
        return {"deploy": f"{commit} 배포를 마쳤습니다.", "rollback": f"{commit} 버전으로 되돌렸습니다.",
                "start": f"{commit} 버전을 다시 시작했습니다.", "stop": "멈췄습니다."}[entry["action"]]
    meaning, todo = explain_reason(entry["reason"])
    kind = "원래" if entry["action"] == "rollback" else "이전"
    after = f"{kind} 버전 {restored_id[:7]}(으)로 돌아왔습니다." if restored_id else "프로그램은 멈춰 있습니다."
    changed = f"전원 모드는 {entry['mode']}로 바꿨습니다. " if entry["action"] == "mode" else ""
    return f"{changed}{commit} 버전이 정상으로 켜지지 않았습니다. {after}\n{meaning} {todo}\n원문: {entry['reason']}"


def print_state(state):
    print(state["title"])
    for text in (state["detail"], state["action"] and "할 일: " + state["action"]):
        if text:
            print("  " + text)
    for check in state["health"]:
        print(f"  {'·' if check['ok'] is None else '✔' if check['ok'] else '✘'} {check['name']}: {check['value']}  {check['meaning']}")
    branch = (state.get("source") or {}).get("branch") or "main"
    for label, about in (("지금 버전", state["current"]), ("되돌아갈 버전", state["rollback_to"]), (f"배포할 버전({branch})", state["latest"])):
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
    parser.add_argument("--target", help="배포 대상(예: jetson, pi). 적지 않으면 보드에 저장된 대상을 쓴다")
    parser.add_argument("--trial", action="store_true", help="deploy와 함께: main 대신 지금 브랜치의 커밋을 배포한다. 자기 보드에서 시험할 때만 쓴다")
    parser.add_argument("--port", type=int, default=8091, help="화면을 열 포트")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.board:
            save_address(args.board)
        if args.command == "web":
            from session import Session
            from web import serve
            serve(Session.from_settings(), args.port)
            return 0
        address = load_address()
        if not address:
            raise BoardError("보드 주소가 없습니다. --board 계정@주소를 붙여 주세요.")
        source = BuiltinTarget(args.target) if args.target else source_from_config(get_source(address))
        ops = Ops(SshBoard(address), source)
        if args.command == "status":
            print_state(ops.read_state())
            return 0
        if args.command == "deploy":
            if not args.trial and not source.fetch():
                err_kind = getattr(source, "last_error_kind", None)
                err_msg = getattr(source, "last_error", None)
                if err_kind not in (None, "network") and isinstance(err_msg, str) and err_msg:
                    raise BoardError(err_msg)
                remote = source.remote_label or "원격 저장소"
                branch = source.branch or "main"
                print(f"{remote}에 연결하지 못해 마지막으로 받은 {branch} 브랜치를 배포합니다.")
            entry = ops.deploy(print, source.trial() if args.trial else source.latest())
        else:
            entry = ops.act(args.command, print)
        print(summarize(entry))
        return 0 if entry["ok"] else 1
    except BoardError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
