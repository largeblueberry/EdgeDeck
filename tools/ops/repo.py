"""Git 실행과 앱 자가 업데이트를 담당한다.

보드별 배포 대상(targets/jetson, targets/pi 등)의 세부 로직은 sources.py(DeploySource)가 맡는다.
기존 호출부와 시험 호환을 위해 기본 대상(jetson)용 래퍼 함수도 함께 제공한다.
"""
import os
import subprocess
import sys
import threading
from pathlib import Path

import paths
from errors import BoardError

REPO = paths.CODE
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEPLOYED = "targets/jetson"  # 기본 배포 대상 폴더 (하위 호환용)
APP_PATHS = ("tools", "docs/FAQ.md")  # 이 앱의 코드와 앱이 보여 주는 글. 이것이 바뀌어야 앱 업데이트를 알린다
MAIN = "origin/main"
HOME = "https://github.com/largeblueberry/EdgeDeck"  # 의견을 받는 곳. 복사해 간 저장소에서도 여기로 모은다
FETCH_SECONDS = 8
CLONE_SECONDS = 45
NEVER_ASK = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "LC_ALL": "C"}  # 로그인 창과 번역으로 동작이 달라지지 않게 한다

_repo_locks_guard = threading.Lock()
_repo_locks = {}  # 저장소 폴더별 잠금. 팀 저장소의 긴 clone이 앱 업데이트 확인을 막지 않는다
_checked = None  # GitHub에서 main을 새로 받았나. 아직 안 해 봤으면 None


class GitCommandError(BoardError):
    """Git 실패의 원문 stderr와 시간 초과 여부를 함께 담는다. 기존 호출부는 BoardError로 그대로 받는다."""

    def __init__(self, message, stderr="", timed_out=False):
        super().__init__(message)
        self.stderr = stderr
        self.timed_out = timed_out


def repo_lock(folder=None):
    """저장소 폴더 하나에 대한 잠금을 돌려준다."""
    key = str(Path(folder if folder is not None else REPO).resolve())
    with _repo_locks_guard:
        lock = _repo_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _repo_locks[key] = lock
        return lock


def _read_core_ssh_command():
    """사용자가 git config에 core.sshCommand를 따로 두었으면 읽는다."""
    try:
        result = subprocess.run(["git", "config", "--get", "core.sshCommand"], capture_output=True, timeout=3,
                                creationflags=NO_WINDOW, env={**os.environ, **NEVER_ASK})
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return ""
    return result.stdout.decode("utf-8", "replace").strip() if result.returncode == 0 else ""


def build_ssh_command(env_command=None, core_command=None):
    """사용자의 GIT_SSH_COMMAND / core.sshCommand를 유지하면서 BatchMode와 ConnectTimeout만 보탠다."""
    base = (env_command if env_command is not None else os.environ.get("GIT_SSH_COMMAND", "")).strip()
    if not base:
        base = (core_command if core_command is not None else _read_core_ssh_command()).strip()
    if not base:
        base = "ssh"
    lower = base.lower()
    extra = []
    if "batchmode" not in lower:
        extra.append("-o BatchMode=yes")
    if "connecttimeout" not in lower:
        extra.append("-o ConnectTimeout=10")
    return f"{base} {' '.join(extra)}" if extra else base


def _git_env(with_ssh=False):
    env = {**os.environ, **NEVER_ASK}
    if with_ssh:
        env["GIT_SSH_COMMAND"] = build_ssh_command()
    return env


def _kill_process_tree(proc):
    """시간 초과 시 Windows의 자식 프로세스(git-remote-https 등)까지 함께 종료해 파이프 대기를 막는다."""
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=5, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def git(*arguments, binary=False, timeout=None, folder=None, with_ssh=False):
    cmd = ["git", *arguments] if folder is False else ["git", "-C", str(folder if folder is not None else REPO), *arguments]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=NO_WINDOW, env=_git_env(with_ssh=with_ssh))
    except FileNotFoundError:
        raise GitCommandError("Git이 설치되어 있지 않습니다.") from None
    try:
        stdout, stderr_bytes = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.communicate(timeout=1)
        except (subprocess.TimeoutExpired, OSError):
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        raise GitCommandError("원격 저장소가 응답하지 않습니다.", timed_out=True) from None
    if proc.returncode != 0:
        stderr = stderr_bytes.decode("utf-8", "replace").strip()
        raise GitCommandError("Git 오류: " + stderr, stderr=stderr)
    return stdout if binary else stdout.decode("utf-8", "replace").strip()


def succeeds(*arguments, folder=None):
    try:
        git(*arguments, folder=folder)
        return True
    except BoardError:
        return False


_describe_cache = {}  # 성공한 커밋 조회만 기억한다. 나중에 fetch로 들어올 커밋의 실패는 기억하지 않는다


def describe(commit, folder=None):
    """커밋의 제목과 만든 사람. 이 노트북에 없는 커밋이면 그렇다고 알린다."""
    repo_str = str(folder if folder is not None else REPO)
    key = (commit, repo_str)
    if key in _describe_cache:
        return dict(_describe_cache[key])
    try:
        subject, author, date, body = git("log", "-1", "--format=%s%x00%an%x00%cI%x00%b", commit, "--", folder=repo_str).split("\0")
        if subject.startswith("Merge pull request") and body.strip():
            subject = body.strip().splitlines()[0]  # GitHub는 PR 제목을 본문에 넣는다
    except BoardError:
        return {"commit": commit, "subject": "(이 노트북에 없는 커밋)", "author": "", "date": ""}
    found = {"commit": commit, "subject": subject, "author": author, "date": date}
    _describe_cache[key] = found
    return dict(found)


describe.cache_clear = _describe_cache.clear


def subjects(range_, *paths_, folder=None):
    args = ["log", "--no-merges", "--format=%h %s", "--abbrev=7", range_]
    clean = [path for path in paths_ if path]
    if clean:
        args.extend(["--", *clean])
    return [f"{line[:7]} {line[8:]}" for line in git(*args, folder=folder).splitlines()]


def fetch(folder=None, remote="origin", branch="main"):
    """원격 브랜치를 새로 받는다. 현장처럼 인터넷이 없으면 마지막으로 받은 것을 쓴다."""
    global _checked
    with repo_lock(folder):
        try:
            git("fetch", "--quiet", remote, branch, timeout=FETCH_SECONDS, folder=folder, with_ssh=True)
            ok = True
        except BoardError:
            ok = False
        if folder is None or Path(folder) == Path(REPO):
            _checked = ok
        return ok


# --- 기본 대상(jetson) 호환 래퍼: 새 코드는 sources.DeploySource를 직접 쓴다 ---

def _default_source():
    from sources import BuiltinTarget
    return BuiltinTarget()


def changes(old, new):
    return _default_source().changes(old, new)


def _clear_changes_cache():
    from sources import clear_caches
    clear_caches()


changes.cache_clear = _clear_changes_cache


def read_about(release):
    return _default_source().read_about(release)


def read_program(commit):
    return _default_source().read_program(commit)


def is_trial(commit):
    return _default_source().is_trial(commit)


def latest():
    return _default_source().latest()


def trial():
    return _default_source().trial()


def pack(commit):
    return _default_source().pack(commit)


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

    new는 앱이 바뀐 커밋만이다(APP_PATHS). 배포 대상 폴더만 바뀌었으면 앱을 다시 켤 일이 없다.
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
