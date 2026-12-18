"""저장소에서 무엇을 배포할지, 이 앱을 새로 받을지 정한다.

배포하는 것은 언제나 GitHub의 main이다. 노트북이 어느 브랜치에 있는지는 상관없다. 시험할 때만 지금 커밋을 보낸다.
"""
import functools
import json
import os
import subprocess
import threading
from pathlib import Path

import paths
from errors import BoardError

REPO = paths.CODE
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEPLOYED = "robot"  # 이 폴더만 보드로 간다
APP_PATHS = ("tools", "docs/FAQ.md")  # 이 앱의 코드와 앱이 보여 주는 글. 이것이 바뀌어야 앱 업데이트를 알린다
MAIN = "origin/main"
HOME = "https://github.com/largeblueberry/JetsonNavPrep"  # 의견을 받는 곳. 복사해 간 저장소에서도 여기로 모은다
FETCH_SECONDS = 8
NEVER_ASK = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}  # 로그인 창이 떠서 멈춰 있지 않게 한다

_fetching = threading.Lock()  # 창이 둘이면 동시에 부른다. git은 동시에 받으면 한쪽이 실패한다
_checked = None  # GitHub에서 main을 새로 받았나. 아직 안 해 봤으면 None


def git(*arguments, binary=False, timeout=None):
    try:
        result = subprocess.run(["git", "-C", str(REPO), *arguments], capture_output=True, timeout=timeout,
                                creationflags=NO_WINDOW, env={**os.environ, **NEVER_ASK})
    except FileNotFoundError:
        raise BoardError("Git이 설치되어 있지 않습니다.") from None
    except subprocess.TimeoutExpired:
        raise BoardError("GitHub가 응답하지 않습니다.") from None
    if result.returncode != 0:
        raise BoardError("Git 오류: " + result.stderr.decode("utf-8", "replace").strip())
    return result.stdout if binary else result.stdout.decode("utf-8", "replace").strip()


def succeeds(*arguments):
    try:
        git(*arguments)
        return True
    except BoardError:
        return False


@functools.lru_cache(maxsize=None)  # 커밋의 제목은 바뀌지 않는다
def describe(commit):
    """커밋의 제목과 만든 사람. 이 노트북에 없는 커밋이면 그렇다고 알린다."""
    try:
        subject, author, date, body = git("log", "-1", "--format=%s%x00%an%x00%cI%x00%b", commit, "--").split("\0")
        if subject.startswith("Merge pull request") and body.strip():
            subject = body.strip().splitlines()[0]  # GitHub는 PR 제목을 본문에 넣는다
    except BoardError:
        return {"commit": commit, "subject": "(이 노트북에 없는 커밋)", "author": "", "date": ""}
    return {"commit": commit, "subject": subject, "author": author, "date": date}


def subjects(range_, *paths):
    return [f"{line[:7]} {line[8:]}" for line in git("log", "--no-merges", "--format=%h %s", "--abbrev=7", range_, "--", *paths).splitlines()]


@functools.lru_cache(maxsize=None)
def changes(old, new):
    """보드로 가는 폴더만 비교한다. (내용이 같은지, 새로 들어가는 커밋, 빠지는 커밋)"""
    try:
        same = git("rev-parse", f"{old}:{DEPLOYED}") == git("rev-parse", f"{new}:{DEPLOYED}")
        return {"same": same, "added": subjects(f"{old}..{new}", DEPLOYED), "removed": subjects(f"{new}..{old}", DEPLOYED)}
    except BoardError:  # 다른 사람이 배포한, 이 노트북에 없는 커밋
        return {"same": False, "added": None, "removed": None}


def read_about(release):
    """그 버전의 프로그램 설명. 지금 것을 쓰면 예전 실행을 잘못 설명한다."""
    try:
        return git("show", f"{release}:{DEPLOYED}/ABOUT.md") if release else None
    except BoardError:  # 설명을 쓰기 전의 버전이거나 이 노트북에 없는 커밋
        return None


def read_program(commit):
    """그 버전의 프로그램이 무엇을 필요로 하는지(robot/program.json)."""
    try:
        wanted = json.loads(git("show", f"{commit}:{DEPLOYED}/program.json"))
        needs, engine, min_app = wanted.get("needs", []), wanted.get("engine"), wanted.get("min_app")
        # 엔진은 폴더 없이 이름만 적는다. 보드의 다른 파일을 가리키지 못하게 한다
        if not isinstance(needs, list) or engine is not None and Path(engine).name != engine:
            raise ValueError
        if min_app is not None and not version_tuple(min_app):
            raise ValueError
        return {"needs": [str(name) for name in needs], "engine": engine, "min_app": min_app}
    except BoardError:  # 이 파일이 생기기 전의 버전. 모두 TensorRT로 추론했다
        return {"needs": ["tensorrt"], "engine": "yolo26n_fp16.engine", "min_app": None}
    except (ValueError, AttributeError, TypeError):
        raise BoardError('robot/program.json을 읽을 수 없습니다. {"needs": ["tensorrt"], "engine": "파일 이름", "min_app": "0.1.0"} 모양인지 확인하세요. '
                         "min_app은 없어도 됩니다.") from None


def is_trial(commit):
    """main에 없는 커밋인지. 이 노트북이 모르는 커밋은 판단하지 않는다."""
    return succeeds("cat-file", "-e", f"{commit}^{{commit}}") and not succeeds("merge-base", "--is-ancestor", commit, MAIN)


# --- 배포할 것 ---

def fetch():
    """GitHub의 main을 새로 받는다. 현장처럼 인터넷이 없으면 마지막으로 받은 것을 쓴다."""
    global _checked
    with _fetching:
        try:
            git("fetch", "--quiet", "origin", "main", timeout=FETCH_SECONDS)
            _checked = True
        except BoardError:
            _checked = False
        return _checked


def latest():
    """배포할 커밋. 저장소를 git clone으로 받지 않았으면 None."""
    try:
        # waiting: 지금 브랜치에만 있어서 이번 배포에 들어가지 않는 커밋. 올린 줄 알고 예전 것을 배포하지 않게 알린다
        return {**describe(git("rev-parse", "--short=10", MAIN)), "checked": _checked,
                "branch": git("rev-parse", "--abbrev-ref", "HEAD"), "waiting": subjects(f"{MAIN}..HEAD", DEPLOYED)}
    except BoardError:
        return None


def trial():
    """main에 합치기 전에 보드에서 시험할 커밋: 지금 브랜치의 마지막 커밋."""
    uncommitted = git("-c", "core.quotePath=false", "status", "--porcelain", "--", DEPLOYED).splitlines()
    if uncommitted:
        raise BoardError("커밋하지 않은 파일이 있어 배포하지 않았습니다: " + ", ".join(line.split(maxsplit=1)[1] for line in uncommitted))
    return describe(git("rev-parse", "--short=10", "HEAD"))


def pack(commit):
    # autocrlf가 켜져 있으면 묶을 때 줄 끝이 윈도우 방식으로 바뀐다
    return git("-c", "core.autocrlf=false", "archive", "--format=tar", commit, DEPLOYED, binary=True)


# --- 이 앱 ---

VERSION = Path(__file__).with_name("VERSION")  # 사람이 읽는 번호. 나눠 줄 때 올린다. 같은 번호 안의 차이는 커밋으로 본다


def app_version():
    """이 노트북의 앱 버전. text는 화면과 의견에 그대로 쓰는 한 줄이다: 0.1.0 (1b39f32), main이 아니면 브랜치도."""
    try:
        number = VERSION.read_text(encoding="utf-8").strip()
    except OSError:
        number = "모름"
    try:
        full, branch = git("rev-parse", "HEAD"), git("rev-parse", "--abbrev-ref", "HEAD")
    except BoardError:
        full, branch = "모름", "모름"
    commit = full[:7]
    text = f"{number} ({commit})" if branch == "main" else f"{number} ({commit}, {branch} 브랜치)"
    return {"number": number, "commit": commit, "full": full, "branch": branch, "text": text}


def version_tuple(text):
    """"0.1.10"을 (0, 1, 10)으로. 글자로 비교하면 "0.1.10"이 "0.1.2"보다 작다. 읽을 수 없으면 None."""
    try:
        return tuple(int(part) for part in str(text).split("."))
    except ValueError:
        return None


def is_newer_app(other, mine=None):
    """other({"number", "commit"}) 앱이 이 노트북의 앱보다 새것인가.

    번호는 사람이 올리므로 잊을 수 있다. 그래서 Git으로 본다: 내 커밋이 그 커밋의 조상이면 그쪽이 새것이다.
    그 커밋을 이 노트북이 아직 받지 않았을 때만 번호로 비교한다.
    """
    mine = mine or app_version()
    theirs = str(other.get("commit") or "")
    if not theirs or theirs == mine["full"]:
        return False
    if succeeds("cat-file", "-e", f"{theirs}^{{commit}}"):
        return succeeds("merge-base", "--is-ancestor", mine["full"], theirs)
    mine_number, their_number = version_tuple(mine["number"]), version_tuple(other.get("number"))
    return bool(mine_number and their_number and their_number > mine_number)


def main_version():
    """GitHub의 main에 있는 앱 번호. 업데이트 알림에 쓴다."""
    try:
        return git("show", f"{MAIN}:tools/ops/VERSION").strip()
    except BoardError:
        return None


def find_update():
    """main을 쓰는 사람에게만 알린다. 다른 브랜치에 있으면 개발하는 중이므로 건드리지 않는다.

    new는 앱이 바뀐 커밋만이다(APP_PATHS). robot/만 바뀌었으면 앱을 다시 켤 일이 없다. 그 버전은 배포할 새 버전으로 보인다.
    """
    nothing = {"new": [], "blocked": "", "checked": True}
    if not fetch():
        return {**nothing, "checked": False}  # 인터넷이 없을 때 "최신 버전입니다"라고 하지 않는다
    try:
        if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
            return nothing
        blocked = ""
        if git("status", "--porcelain", "--untracked-files=no"):
            blocked = "이 노트북에서 고친 파일이 있어 자동으로 받지 않습니다. 고친 것을 커밋하거나 되돌린 뒤 다시 열어 주세요."
        elif not succeeds("merge-base", "--is-ancestor", "HEAD", MAIN):
            blocked = "이 노트북의 main에만 있는 커밋이 있어 자동으로 받지 않습니다."
        return {"new": subjects(f"HEAD..{MAIN}", *APP_PATHS), "blocked": blocked, "number": main_version(), "mine": app_version()["number"], "checked": True}
    except BoardError:
        return nothing


def update():
    """앱을 새로 받는다. 앞으로 감기만 하므로 이 노트북에서 고친 것을 덮어쓰지 않는다."""
    found = find_update()
    if found["blocked"]:
        raise BoardError(found["blocked"])
    if not found["new"]:
        raise BoardError("받을 새 버전이 없습니다. 인터넷 연결을 확인하세요.")
    git("merge", "--ff-only", "--quiet", MAIN)
