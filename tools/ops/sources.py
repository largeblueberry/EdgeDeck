"""보드에 배포할 코드 소스(DeploySource)와 릴리스 식별자(release_id)를 다룬다.

앱 자신의 업데이트(repo.py)와 보드별 배포 대상(targets/jetson, targets/pi, 외부 Git 저장소)을 분리한다.
보드의 릴리스 폴더 이름과 RELEASE 파일에는 '<커밋>-<대상>' 형식의 release_id를 쓰고,
Git에 묻기 전에는 반드시 parse_release_id()로 순수 커밋과 대상을 나눈다.
"""
import copy
import hashlib
import io
import json
import os
import re
import shutil
import stat
import tarfile
import time
from abc import ABC, abstractmethod
from pathlib import Path
from urllib.parse import urlsplit

import paths
import repo
from errors import BoardError

DEFAULT_TARGET = "jetson"
BUILTIN_TARGETS = ("jetson", "pi")
DEFAULT_BRANCH = "main"
SERVICE_FILE = "robot-infer.service"
TARGET_ROOT = "targets"
COMMON_DIR = f"{TARGET_ROOT}/common"
LEGACY_DIR = "robot"
RELEASE_ID_RE = re.compile(r"^[0-9a-zA-Z._-]+$")
TARGET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
SCP_GIT_URL_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:[^\s:][^\s]*$")
BAD_BRANCH_CHARS_RE = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")
LEGACY_PROGRAM = {"needs": ["tensorrt"], "engine": "yolo26n_fp16.engine", "min_app": None}

# 커밋의 내용은 변하지 않으므로 성공한 조회 결과만 기억한다.
# 커밋을 못 찾은 결과는 기억하지 않는다(나중에 fetch로 들어올 수 있다).
_known_commits = set()
_paths_cache = {}
_tree_cache = {}
_changes_cache = {}


def clear_caches():
    _known_commits.clear()
    _paths_cache.clear()
    _tree_cache.clear()
    _changes_cache.clear()


def make_release_id(commit, source_id):
    """보드에 저장하는 릴리스 식별자: '<커밋>-<대상>'. 같은 커밋에서 대상을 바꿔도 별도 릴리스로 구분한다."""
    commit = str(commit or "").strip()
    source_id = str(source_id or "").strip()
    if not commit:
        return ""
    return f"{commit}-{source_id}" if source_id else commit


def parse_release_id(value):
    """보드의 릴리스 식별자를 (순수 커밋, 대상 id 또는 None)으로 나눈다.

    Git 커밋 해시에는 '-'가 없으므로 첫 '-'로 나누면 모호하지 않다.
    접미사가 없는 옛 버전('abc1234567')은 (commit, None)을 돌려준다.
    """
    if not value:
        return None, None
    text = str(value).strip()
    if "-" in text:
        commit, source_id = text.split("-", 1)
        if commit and source_id:
            return commit, source_id
    return text, None


def effective_source_id(source_id):
    """접미사가 없는 옛 버전(None)은 비교할 때 기존 robot/(지금의 jetson)으로 본다."""
    return source_id or DEFAULT_TARGET


def is_release_id(value):
    """보드 셸 명령과 폴더 이름에 안전하게 쓸 수 있는 릴리스 식별자인지."""
    return (isinstance(value, str) and bool(RELEASE_ID_RE.fullmatch(value))
            and not value.startswith("-") and ".." not in value)


def validate_git_url(url, *, _allow_local=False):
    """외부 Git 저장소 주소를 검사한다.

    운영 경로에서는 https://, ssh://, git@호스트:경로만 허용한다.
    _allow_local은 자동 시험에서 ExternalGitSource 생성자 내부로만 쓰며, 설정 파일이나 API로는 켤 수 없다.
    """
    if not isinstance(url, str):
        raise BoardError("저장소 주소를 적어 주세요.")
    text = url.strip()
    if not text or len(text) > 500 or text.startswith("-") or any(ord(ch) < 32 or ch.isspace() for ch in text):
        raise BoardError("저장소 주소 형식이 올바르지 않습니다.")
    if _allow_local:
        return text
    lower = text.lower()
    if lower.startswith("https://"):
        parsed = urlsplit(text)
        if parsed.username is not None or parsed.password is not None:
            raise BoardError("HTTPS 주소에는 아이디나 토큰을 넣지 마세요. 공개 주소나 SSH 주소를 사용하세요.")
        if not parsed.hostname or parsed.query or parsed.fragment or not parsed.path.strip("/"):
            raise BoardError("HTTPS 저장소 주소 형식이 올바르지 않습니다. 예: https://github.com/team/repo.git")
        return text
    if lower.startswith("ssh://"):
        parsed = urlsplit(text)
        if parsed.password is not None:
            raise BoardError("SSH 주소에는 비밀번호를 넣지 마세요.")
        if not parsed.hostname or parsed.query or parsed.fragment or not parsed.path.strip("/"):
            raise BoardError("SSH 저장소 주소 형식이 올바르지 않습니다. 예: ssh://git@github.com/team/repo.git")
        return text
    if SCP_GIT_URL_RE.fullmatch(text):
        host = text.split("@", 1)[1].split(":", 1)[0]
        path_part = text.split(":", 1)[1]
        if host.startswith("-") or path_part.startswith("-") or ".." in path_part.split("/"):
            raise BoardError("SSH 저장소 주소 형식이 올바르지 않습니다. 예: git@github.com:team/repo.git")
        return text
    raise BoardError("저장소 주소는 https://, ssh://, git@호스트:경로 형식만 지원합니다.")


def validate_git_branch(branch):
    """외부 Git 저장소의 브랜치 이름을 검사한다. 비어 있으면 기본 main."""
    text = DEFAULT_BRANCH if branch is None else str(branch).strip()
    if not text:
        return DEFAULT_BRANCH
    parts = text.split("/")
    if (len(text) > 120 or text.startswith("-") or text == "@"
            or text.startswith(("/", ".")) or text.endswith(("/", ".", ".lock"))
            or ".." in text or "//" in text or "@{" in text
            or BAD_BRANCH_CHARS_RE.search(text)
            or any(not part or part.startswith(".") or part.endswith(".lock") for part in parts)):
        raise BoardError("브랜치 이름이 올바르지 않습니다.")
    return text


def validate_git_subdir(subdir):
    """저장소 안의 배포 폴더 경로를 검사하고 정규화한다. 비어 있으면 저장소 맨 위('')."""
    if subdir is None:
        return ""
    text = str(subdir).strip()
    if text in ("", ".", "./"):
        return ""
    if text.startswith(("-", "/")) or "\\" in text or ":" in text or any(ord(ch) < 32 for ch in text):
        raise BoardError("배포 폴더 경로가 올바르지 않습니다. 저장소 안의 상대 경로를 적어 주세요.")
    parts = text.rstrip("/").split("/")
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise BoardError("배포 폴더 경로가 올바르지 않습니다. 저장소 안의 상대 경로를 적어 주세요.")
    return "/".join(parts)


def canonical_git_url(url):
    """끝 '/'와 '.git' 차이를 없앤 비교·해시용 주소."""
    text = str(url or "").strip().rstrip("/")
    if text.lower().endswith(".git"):
        text = text[:-4]
    lower = text.lower()
    if lower.startswith(("https://", "ssh://")):
        parsed = urlsplit(text)
        host = (parsed.hostname or "").lower()
        userinfo = f"{parsed.username}@" if parsed.username else ""
        port = f":{parsed.port}" if parsed.port else ""
        return f"{parsed.scheme.lower()}://{userinfo}{host}{port}{parsed.path}"
    if SCP_GIT_URL_RE.fullmatch(text):
        user, rest = text.split("@", 1)
        host, path_part = rest.split(":", 1)
        return f"{user}@{host.lower()}:{path_part}"
    return text


def repo_cache_key(url):
    """같은 저장소 URL은 여러 보드·폴더가 bare 캐시 하나를 공유한다."""
    return hashlib.sha256(canonical_git_url(url).encode("utf-8")).hexdigest()[:12]


def external_source_id(url, subdir):
    """외부 저장소 대상 id('git_<hash6>'). 브랜치는 넣지 않아 브랜치만 바꿔도 커밋 비교가 이어진다."""
    digest = hashlib.sha256(f"{canonical_git_url(url)}\0{subdir}".encode("utf-8")).hexdigest()[:6]
    return f"git_{digest}"


def repo_display_name(url):
    """화면에 보여 줄 저장소 이름. 해시 대신 사람이 읽는 이름을 쓴다."""
    cleaned = canonical_git_url(url).replace("\\", "/").rstrip("/")
    if ":" in cleaned and not cleaned.lower().startswith(("https://", "ssh://", "file://")):
        cleaned = cleaned.split(":", 1)[1]
    name = cleaned.rsplit("/", 1)[-1]
    return name or "외부 저장소"


def _meta_path(cache_key):
    return paths.repos() / f"{cache_key}.meta.json"


def _save_repo_meta(cache_key, url, source_id, label):
    """캐시 옆에 작은 메타를 남겨, 다른 대상으로 바꾼 뒤에도 옛 버전의 저장소 이름을 표시한다."""
    meta_file = _meta_path(cache_key)
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    try:
        loaded = json.loads(meta_file.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        pass
    sources_map = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    sources_map[source_id] = label
    payload = {"url": url, "repo_name": repo_display_name(url), "sources": sources_map}
    temporary = meta_file.with_name(meta_file.name + f".{os.getpid()}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as file:
            file.write(json.dumps(payload, ensure_ascii=False, indent=2))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, meta_file)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _find_meta_entry(source_id):
    """저장된 외부 저장소 메타에서 source_id의 (표시 이름, bare 캐시 폴더)를 찾는다."""
    repos_dir = paths.repos()
    if not repos_dir.is_dir():
        return None, None
    for meta_file in repos_dir.glob("*.meta.json"):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        sources_map = data.get("sources") if isinstance(data, dict) else None
        if isinstance(sources_map, dict) and source_id in sources_map:
            cache_key = meta_file.name[:-len(".meta.json")]
            cache_dir = repos_dir / cache_key
            return str(sources_map[source_id]), (cache_dir if (cache_dir / "HEAD").is_file() else None)
    return None, None


def resolve_source_label(source_id):
    """source_id를 사람이 읽는 이름으로 바꾼다. 메타에 없으면 id를 그대로 돌려준다."""
    tid = effective_source_id(source_id)
    if tid in BUILTIN_TARGETS:
        return tid
    label, _ = _find_meta_entry(tid)
    return label or tid


def find_cached_repo_for_source(source_id):
    """대상을 바꾼 뒤에도 옛 버전의 커밋 제목을 찾을 수 있도록 로컬 저장소 폴더를 찾는다."""
    tid = effective_source_id(source_id)
    if tid in BUILTIN_TARGETS:
        return repo.REPO
    _, cache_dir = _find_meta_entry(tid)
    return cache_dir


class GitSyncError(BoardError):
    """원격 저장소 동기화 실패의 분류(kind: network, host_key, branch, auth, cache, other)를 함께 담는다."""

    def __init__(self, message, kind="other"):
        super().__init__(message)
        self.kind = kind


def _remove_tree(path):
    """Windows에서 Git 객체의 읽기 전용 파일까지 포함해 캐시 폴더를 확실히 지운다."""
    if not path.exists():
        return

    def _retry(func, target, _exc):
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        func(target)

    try:
        shutil.rmtree(path, onexc=_retry)
    except TypeError:
        shutil.rmtree(path, onerror=_retry)


def _copy_tar_member(src_tar, dst_tar, member, dst_name, rel):
    """tar 항목 하나를 복사한다. 대상이 없는 심볼릭 링크는 KeyError 대신 한글 안내로 막는다."""
    info = copy.copy(member)
    info.name = dst_name
    if member.issym() or member.islnk():
        try:
            src_tar.extractfile(member)
        except KeyError:
            raise BoardError(f"대상이 없는 심볼릭 링크({rel})가 있어 배포할 수 없습니다. 링크를 고치거나 지워 주세요.") from None
        dst_tar.addfile(info)
        return
    payload = src_tar.extractfile(member)
    dst_tar.addfile(info, payload)


def classify_git_error_info(error, url, branch):
    """Git 실패 원문을 (분류 kind, 한글 안내)로 나눈다.

    SSH 연결이 끊겼을 때도 Git이 'correct access rights'를 함께 출력하므로,
    반드시 호스트 키·연결 오류를 권한/저장소 없음보다 먼저 확인한다.
    """
    if getattr(error, "timed_out", False):
        return "network", "원격 저장소가 응답하지 않습니다. 인터넷 연결과 주소를 확인하세요."
    stderr = getattr(error, "stderr", "") or str(error)
    lower = stderr.lower()
    if any(word in lower for word in ("host key verification failed", "remote host identification has changed", "known_hosts")):
        return "host_key", ("처음 접속하는 SSH 서버이거나 호스트 키가 바뀌었습니다. "
                            "터미널에서 한 번 연결해 호스트를 등록한 뒤 다시 시도하세요.")
    if any(word in lower for word in (
        "could not resolve host", "failed to connect", "connection refused", "connection timed out",
        "connection reset", "network is unreachable", "no route to host", "temporary failure in name resolution",
        "name or service not known", "operation timed out", "ssh: connect to host", "kex_exchange_identification",
        "recv failure", "ssl_connect", "schannel:", "timed out", "could not connect to server",
    )):
        return "network", "저장소 서버에 연결하지 못했습니다. 인터넷 연결과 주소를 확인하세요."
    if any(word in lower for word in ("couldn't find remote ref", "remote branch ", "not found in upstream", "does not match any")):
        return "branch", f"'{branch}' 브랜치를 찾지 못했습니다. 브랜치 이름을 확인하세요."
    if any(word in lower for word in (
        "repository", "not found", "authentication failed", "permission denied",
        "could not read username", "could not read password", "publickey", "access rights",
        "returned error: 401", "returned error: 403", "returned error: 404", "terminal prompts disabled",
    )):
        return "auth", ("저장소를 찾을 수 없거나 접근 권한이 없습니다. 주소와 공개 여부를 확인하세요. "
                        "비공개 저장소는 이 PC의 OpenSSH 키(git@...)가 등록돼 있어야 합니다(소스트리의 PuTTY 키와 다를 수 있습니다).")
    first_line = next((line.strip() for line in stderr.splitlines() if line.strip()), str(error))
    return "other", f"원격 저장소를 확인하지 못했습니다: {first_line}"


def classify_git_error(error, url, branch):
    return classify_git_error_info(error, url, branch)[1]


def default_source_config():
    return {"kind": "builtin", "target": DEFAULT_TARGET}


def normalize_source_config(config):
    """보드별 배포 소스 설정을 검증하고 표준 dict로 돌려준다."""
    if config is None:
        return default_source_config()
    if isinstance(config, str):
        config = {"kind": "builtin", "target": config}
    if not isinstance(config, dict):
        raise BoardError("배포 대상 설정 형식이 올바르지 않습니다.")
    kind = str(config.get("kind") or "builtin").strip()
    if kind == "builtin":
        target = str(config.get("target") or DEFAULT_TARGET).strip()
        if not TARGET_NAME_RE.fullmatch(target) or target not in BUILTIN_TARGETS:
            raise BoardError(f"지원하지 않는 배포 대상입니다: {target} (가능한 대상: {', '.join(BUILTIN_TARGETS)})")
        return {"kind": "builtin", "target": target}
    if kind == "git":
        url = validate_git_url(config.get("url"), _allow_local=False)
        branch = validate_git_branch(config.get("branch"))
        subdir = validate_git_subdir(config.get("subdir"))
        return {"kind": "git", "url": url, "branch": branch, "subdir": subdir}
    raise BoardError(f"지원하지 않는 배포 대상 종류입니다: {kind}")


def source_from_config(config, repo_dir=None):
    """저장된 설정으로 DeploySource를 만든다. 읽지 못하는 설정은 jetson으로 바꾸지 않고 BrokenSource로 막는다."""
    try:
        cfg = normalize_source_config(config)
    except BoardError as error:
        return BrokenSource(config, str(error))
    if cfg["kind"] == "git":
        return ExternalGitSource(cfg["url"], cfg["branch"], cfg["subdir"])
    return BuiltinTarget(cfg["target"], repo_dir=repo_dir)


def _parse_program_json(text, path_label):
    try:
        wanted = json.loads(text)
        needs, engine, min_app = wanted.get("needs", []), wanted.get("engine"), wanted.get("min_app")
        # 엔진은 폴더 없이 이름만 적는다. 보드의 다른 파일을 가리키지 못하게 한다
        if not isinstance(needs, list) or engine is not None and Path(engine).name != engine:
            raise ValueError
        if min_app is not None and not repo.version_tuple(min_app):
            raise ValueError
        return {"needs": [str(name) for name in needs], "engine": engine, "min_app": min_app}
    except (ValueError, AttributeError, TypeError):
        raise BoardError(f'{path_label}을(를) 읽을 수 없습니다. {{"needs": ["tensorrt"], "engine": "파일 이름", "min_app": "0.1.0"}} 모양인지 확인하세요. '
                         "min_app은 없어도 됩니다.") from None


class DeploySource(ABC):
    """보드 하나에 배포할 코드의 출처. Ops는 이 인터페이스만 안다."""

    id = ""
    label = ""
    paths = ()
    branch = DEFAULT_BRANCH
    remote_label = "GitHub"
    is_external = False
    last_error = None
    last_error_kind = None

    @property
    @abstractmethod
    def root(self) -> Path:
        """이 소스의 로컬 Git 저장소 폴더."""

    def release_id(self, commit):
        return make_release_id(commit, self.id)

    def describe_config(self):
        return {"id": self.id, "label": self.label, "branch": self.branch, "paths": list(self.paths)}

    def sync(self):
        """원격 저장소를 확인하고 받는다. 실패하면 이유를 BoardError로 알린다."""
        if not self.fetch():
            raise BoardError(f"{self.remote_label}에서 {self.branch} 브랜치를 확인하지 못했습니다.")

    @abstractmethod
    def fetch(self):
        """원격 저장소에서 배포 브랜치를 새로 받는다. 성공하면 True."""

    @abstractmethod
    def latest(self):
        """배포할 커밋 정보 dict 또는 None."""

    @abstractmethod
    def trial(self):
        """현재 작업 브랜치의 시험 배포 커밋. 커밋하지 않은 변경이 있으면 BoardError."""

    @abstractmethod
    def describe(self, commit_or_release):
        """순수 커밋의 제목·작성자·시각. 릴리스 식별자를 넘겨도 순수 커밋으로 분리해 조회한다."""

    @abstractmethod
    def is_trial(self, commit_or_release):
        """배포 브랜치에 없는 시험 커밋인지."""

    @abstractmethod
    def changes(self, old_release_id, new_commit_or_release):
        """이전 릴리스와 새 커밋의 차이. 대상이 다르면 같은 커밋이어도 same=False."""

    @abstractmethod
    def read_program(self, commit_or_release):
        """그 버전의 program.json 요구 조건."""

    @abstractmethod
    def read_about(self, commit_or_release):
        """그 버전의 ABOUT.md 설명. 없으면 None."""

    @abstractmethod
    def pack(self, commit_or_release):
        """보드의 ~/robot/releases/<release_id>에 풀 tar bytes. common/을 프로그램 폴더에 flat하게 합친다."""


class BrokenSource(DeploySource):
    """저장된 배포 대상 설정을 읽지 못할 때 쓴다. 조용히 jetson으로 바꾸지 않고 배포를 막는다."""

    id = "broken"
    label = "설정 오류"
    paths = ()
    branch = ""
    remote_label = ""
    is_external = False

    def __init__(self, raw_config, reason):
        self.raw_config = raw_config
        self.reason = f"저장된 배포 대상 설정을 읽지 못했습니다({reason}). 배포 대상을 다시 설정하세요."

    @property
    def root(self) -> Path:
        return repo.REPO

    def describe_config(self):
        return {"kind": "invalid", "id": self.id, "label": self.label, "branch": "", "paths": [], "error": self.reason}

    def sync(self):
        raise BoardError(self.reason)

    def fetch(self):
        return False

    def latest(self):
        return None

    def trial(self):
        raise BoardError(self.reason)

    def describe(self, commit_or_release):
        commit, _ = parse_release_id(commit_or_release)
        return {"commit": commit or "", "subject": "(이 노트북에 없는 커밋)", "author": "", "date": ""}

    def is_trial(self, commit_or_release):
        return False

    def changes(self, old_release_id, new_commit_or_release):
        return {"same": False, "added": None, "removed": None}

    def read_program(self, commit_or_release):
        return {"needs": [], "engine": None, "min_app": None, "broken": self.reason}

    def read_about(self, commit_or_release):
        return None

    def pack(self, commit_or_release):
        raise BoardError(self.reason)


class BuiltinTarget(DeploySource):
    """EdgeDeck 저장소 안의 targets/<target> (+ targets/common) 배포 대상."""

    branch = DEFAULT_BRANCH
    remote_label = "GitHub"
    is_external = False
    last_error = None
    last_error_kind = None

    def __init__(self, target=DEFAULT_TARGET, repo_dir=None):
        if not isinstance(target, str) or not TARGET_NAME_RE.fullmatch(target):
            raise BoardError(f"배포 대상 이름 형식이 올바르지 않습니다: {target}")
        self.id = target
        self.label = target
        self.subdir = f"{TARGET_ROOT}/{target}"
        self.paths = (self.subdir, COMMON_DIR)
        self._repo_dir = Path(repo_dir) if repo_dir is not None else None

    @property
    def root(self) -> Path:
        return self._repo_dir if self._repo_dir is not None else repo.REPO

    def describe_config(self):
        return {"kind": "builtin", "target": self.id, "id": self.id, "label": self.label,
                "branch": self.branch, "paths": list(self.paths)}

    def _has_tree(self, commit, path):
        return repo.succeeds("cat-file", "-e", f"{commit}:{path}", folder=self.root)

    def _has_commit(self, commit):
        if not commit:
            return False
        key = (str(self.root), commit)
        if key in _known_commits:
            return True
        if repo.succeeds("cat-file", "-e", f"{commit}^{{commit}}", folder=self.root):
            _known_commits.add(key)
            return True
        return False

    def _paths_at(self, commit, target_id=None):
        """특정 커밋에서 이 대상이 가리키는 경로 목록. targets/jetson이 없는 옛 커밋은 robot/으로 폴백한다."""
        tid = target_id or self.id
        key = (str(self.root), commit, tid)
        if key in _paths_cache:
            return _paths_cache[key]
        if not self._has_commit(commit):
            return ()
        subdir = f"{TARGET_ROOT}/{tid}"
        if self._has_tree(commit, subdir):
            found = (subdir, COMMON_DIR) if self._has_tree(commit, COMMON_DIR) else (subdir,)
        elif tid == DEFAULT_TARGET and self._has_tree(commit, LEGACY_DIR):
            found = (LEGACY_DIR,)
        else:
            found = ()
        _paths_cache[key] = found
        return found

    def _tree_hash(self, commit, path):
        key = (str(self.root), commit, path)
        if key not in _tree_cache:
            _tree_cache[key] = repo.git("rev-parse", f"{commit}:{path}", folder=self.root)
        return _tree_cache[key]

    def _working_watch_paths(self):
        """현재 작업 트리와 main 사이에서 감시할 경로 목록."""
        watch = list(self.paths)
        if self.id == DEFAULT_TARGET:
            # robot/ -> targets/jetson 이동 과도기나 구 저장소 시험에서는 robot/도 함께 감시한다
            if (self.root / LEGACY_DIR).exists() and not (self.root / self.subdir).exists():
                watch.append(LEGACY_DIR)
        return tuple(dict.fromkeys(watch))

    def fetch(self):
        return repo.fetch(folder=self.root)

    def describe(self, commit_or_release):
        commit, _ = parse_release_id(commit_or_release)
        return repo.describe(commit or "", folder=self.root)

    def is_trial(self, commit_or_release):
        commit, _ = parse_release_id(commit_or_release)
        if not commit:
            return False
        return (self._has_commit(commit)
                and not repo.succeeds("merge-base", "--is-ancestor", commit, repo.MAIN, folder=self.root))

    def latest(self):
        try:
            refs = repo.git("rev-parse", repo.MAIN, "HEAD", folder=self.root).splitlines()
            if len(refs) < 2:
                return None
            main_commit, head_commit = refs[0][:10], refs[1][:10]
            watch = tuple(dict.fromkeys((*self._paths_at(main_commit), *self._paths_at(head_commit), *self._working_watch_paths())))
            waiting = [] if main_commit == head_commit or not watch else repo.subjects(f"{repo.MAIN}..HEAD", *watch, folder=self.root)
            return {
                **repo.describe(main_commit, folder=self.root),
                "checked": repo._checked,
                "branch": repo.git("rev-parse", "--abbrev-ref", "HEAD", folder=self.root),
                "waiting": waiting,
            }
        except BoardError:
            return None

    def trial(self):
        watch = self._working_watch_paths()
        uncommitted = repo.git("-c", "core.quotePath=false", "status", "--porcelain", "--", *watch, folder=self.root).splitlines()
        if uncommitted:
            raise BoardError("커밋하지 않은 파일이 있어 배포하지 않았습니다: " + ", ".join(line.split(maxsplit=1)[1] for line in uncommitted))
        return repo.describe(repo.git("rev-parse", "--short=10", "HEAD", folder=self.root), folder=self.root)

    def changes(self, old_release_id, new_commit_or_release):
        """이전 릴리스와 새 커밋을 비교한다. 접미사 없는 옛 버전은 jetson으로 본다."""
        old_commit, old_src = parse_release_id(old_release_id)
        new_commit, new_src = parse_release_id(new_commit_or_release)
        target_id = new_src or self.id
        old_effective = effective_source_id(old_src)
        if old_effective != target_id:
            return {"same": False, "added": [], "removed": [], "target_changed": True,
                    "from_source": old_effective, "to_source": target_id,
                    "from_label": resolve_source_label(old_effective), "to_label": self.label}
        key = (str(self.root), target_id, old_commit, new_commit)
        if key in _changes_cache:
            cached = _changes_cache[key]
            return {"same": cached["same"], "added": list(cached["added"]), "removed": list(cached["removed"])}
        if not self._has_commit(old_commit) or not self._has_commit(new_commit):
            return {"same": False, "added": None, "removed": None}
        old_paths = self._paths_at(old_commit, target_id)
        new_paths = self._paths_at(new_commit, target_id)
        same = bool(old_paths) and old_paths == new_paths and all(
            self._tree_hash(old_commit, path) == self._tree_hash(new_commit, path) for path in old_paths
        )
        watch = tuple(dict.fromkeys((*old_paths, *new_paths)))
        added = repo.subjects(f"{old_commit}..{new_commit}", *watch, folder=self.root) if watch else []
        removed = repo.subjects(f"{new_commit}..{old_commit}", *watch, folder=self.root) if watch else []
        _changes_cache[key] = {"same": same, "added": tuple(added), "removed": tuple(removed)}
        return {"same": same, "added": added, "removed": removed}

    def read_program(self, commit_or_release):
        commit, old_src = parse_release_id(commit_or_release)
        if not commit:
            return dict(LEGACY_PROGRAM)
        tid = effective_source_id(old_src) if old_src else self.id
        subdir = f"{TARGET_ROOT}/{tid}"
        if self._has_tree(commit, subdir):
            try:
                text = repo.git("show", f"{commit}:{subdir}/program.json", folder=self.root)
            except BoardError:
                return dict(LEGACY_PROGRAM) if tid == DEFAULT_TARGET else {"needs": [], "engine": None, "min_app": None}
            return _parse_program_json(text, f"{subdir}/program.json")
        if tid == DEFAULT_TARGET and self._has_tree(commit, LEGACY_DIR):
            try:
                text = repo.git("show", f"{commit}:{LEGACY_DIR}/program.json", folder=self.root)
            except BoardError:
                return dict(LEGACY_PROGRAM)
            return _parse_program_json(text, f"{LEGACY_DIR}/program.json")
        if tid == DEFAULT_TARGET and not self._has_commit(commit):
            return dict(LEGACY_PROGRAM)
        # main에 아직 대상 폴더가 없어도 보드 환경 화면은 열려야 한다. 배포만 environment.check_needs()에서 막는다
        return {"needs": [], "engine": None, "min_app": None, "missing": subdir}

    def read_about(self, commit_or_release):
        commit, old_src = parse_release_id(commit_or_release)
        if not commit:
            return None
        tid = effective_source_id(old_src) if old_src else self.id
        candidates = [f"{TARGET_ROOT}/{tid}/ABOUT.md"]
        if old_src is None and tid != DEFAULT_TARGET:
            # 접미사 없는 옛 실행은 기존 robot/(jetson)에서 왔으므로 폴백한다
            candidates.append(f"{TARGET_ROOT}/{DEFAULT_TARGET}/ABOUT.md")
        if tid == DEFAULT_TARGET or old_src is None:
            candidates.append(f"{LEGACY_DIR}/ABOUT.md")
        for path in candidates:
            try:
                return repo.git("show", f"{commit}:{path}", folder=self.root)
            except BoardError:
                continue
        return None

    def pack(self, commit_or_release):
        """대상 폴더와 common/을 아카이브 내 단일 'robot/' 폴더에 flat하게 합쳐 묶는다. 파일 이름이 겹치면 막는다."""
        commit, _ = parse_release_id(commit_or_release)
        paths_to_pack = self._paths_at(commit)
        if not paths_to_pack:
            raise BoardError(f"이 버전({(commit or '')[:7]})에는 {self.subdir} 폴더가 없습니다.")
        output = io.BytesIO()
        seen_files = {}
        seen_dirs = set()
        with tarfile.open(fileobj=output, mode="w") as dst_tar:
            root_dir = tarfile.TarInfo("robot")
            root_dir.type = tarfile.DIRTYPE
            root_dir.mode = 0o755
            dst_tar.addfile(root_dir)
            seen_dirs.add("robot")
            for base_path in paths_to_pack:
                # autocrlf가 켜져 있으면 묶을 때 줄 끝이 윈도우 방식으로 바뀐다
                raw = repo.git("-c", "core.autocrlf=false", "archive", "--format=tar", commit, base_path, binary=True, folder=self.root)
                prefix = base_path.rstrip("/") + "/"
                with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as src_tar:
                    for member in src_tar.getmembers():
                        name = member.name.rstrip("/")
                        if name == base_path.rstrip("/") or not member.name.startswith(prefix):
                            continue
                        rel = member.name[len(prefix):].rstrip("/")
                        if not rel:
                            continue
                        dst_name = f"robot/{rel}"
                        if member.isdir():
                            if dst_name in seen_dirs:
                                continue
                            seen_dirs.add(dst_name)
                            info = copy.copy(member)
                            info.name = dst_name
                            dst_tar.addfile(info)
                            continue
                        if dst_name in seen_files:
                            raise BoardError(f"배포 파일 이름이 겹칩니다: {rel} ({seen_files[dst_name]} / {member.name})")
                        seen_files[dst_name] = member.name
                        _copy_tar_member(src_tar, dst_tar, member, dst_name, rel)
        return output.getvalue()


class ExternalGitSource(DeploySource):
    """외부 Git 저장소(공개 HTTPS 또는 PC 기존 SSH 키)의 지정 브랜치·폴더를 읽기 전용 bare 캐시로 관리한다."""

    is_external = True

    def __init__(self, url, branch=DEFAULT_BRANCH, subdir="", *, _allow_local=False):
        self.url = validate_git_url(url, _allow_local=_allow_local)
        self.branch = validate_git_branch(branch)
        self.subdir = validate_git_subdir(subdir)
        self._cache_key = repo_cache_key(self.url)
        self._repo_name = repo_display_name(self.url)
        self.id = external_source_id(self.url, self.subdir)
        self.label = f"{self._repo_name}/{self.subdir}" if self.subdir else self._repo_name
        self.remote_label = self._repo_name
        self.paths = (self.subdir,) if self.subdir else ()
        self._checked = None
        self.last_error = None
        self.last_error_kind = None

    @property
    def root(self) -> Path:
        return paths.repos() / self._cache_key

    @property
    def remote_ref(self) -> str:
        return f"refs/remotes/origin/{self.branch}"

    def describe_config(self):
        return {
            "kind": "git", "id": self.id, "label": self.label,
            "url": self.url, "branch": self.branch, "subdir": self.subdir,
            "paths": list(self.paths),
        }

    def _is_valid_cache(self):
        cache_dir = self.root
        return (cache_dir / "HEAD").is_file() and repo.succeeds("rev-parse", "--is-bare-repository", folder=cache_dir)

    def _has_commit(self, commit):
        if not commit or not (self.root / "HEAD").is_file():
            return False
        key = (str(self.root), commit)
        if key in _known_commits:
            return True
        if repo.succeeds("cat-file", "-e", f"{commit}^{{commit}}", folder=self.root):
            _known_commits.add(key)
            return True
        return False

    def _has_tree(self, commit, path):
        if not path:
            return self._has_commit(commit)
        try:
            return repo.git("cat-file", "-t", f"{commit}:{path}", folder=self.root) == "tree"
        except BoardError:
            return False

    def _has_blob(self, commit, path):
        try:
            return repo.git("cat-file", "-t", f"{commit}:{path}", folder=self.root) == "blob"
        except BoardError:
            return False

    def _tree_hash(self, commit):
        path_key = self.subdir or "__ROOT__"
        key = (str(self.root), commit, path_key)
        if key not in _tree_cache:
            spec = f"{commit}:{self.subdir}" if self.subdir else f"{commit}^{{tree}}"
            _tree_cache[key] = repo.git("rev-parse", spec, folder=self.root)
        return _tree_cache[key]

    def _fetch_into_cache(self):
        """bare 캐시를 만들거나 갱신한다. 실패 시 원인을 분류해 GitSyncError로 던진다."""
        cache_dir = self.root
        refspec = f"+refs/heads/{self.branch}:{self.remote_ref}"
        with repo.repo_lock(cache_dir):
            if cache_dir.exists() and not self._is_valid_cache():
                try:
                    _remove_tree(cache_dir)
                except OSError as error:
                    raise GitSyncError(f"깨진 저장소 캐시를 지우지 못했습니다({cache_dir.name}): {error}", kind="cache") from None
            if not cache_dir.exists():
                cache_dir.parent.mkdir(parents=True, exist_ok=True)
                tmp_dir = cache_dir.parent / f".tmp-{self._cache_key}-{os.getpid()}-{int(time.time() * 1000)}"
                try:
                    repo.git("init", "--quiet", "--bare", str(tmp_dir), folder=False, timeout=repo.FETCH_SECONDS)
                    repo.git("remote", "add", "origin", self.url, folder=tmp_dir, timeout=repo.FETCH_SECONDS)
                    repo.git("fetch", "--quiet", "--no-tags", "--prune", "origin", refspec,
                             folder=tmp_dir, timeout=repo.CLONE_SECONDS, with_ssh=True)
                    os.replace(tmp_dir, cache_dir)
                except BoardError as error:
                    try:
                        _remove_tree(tmp_dir)
                    except OSError:
                        pass
                    kind, message = classify_git_error_info(error, self.url, self.branch)
                    raise GitSyncError(message, kind=kind) from None
                except OSError as error:
                    try:
                        _remove_tree(tmp_dir)
                    except OSError:
                        pass
                    raise GitSyncError(f"저장소 캐시를 만들지 못했습니다: {error}", kind="cache") from None
            else:
                try:
                    repo.git("remote", "set-url", "origin", self.url, folder=cache_dir, timeout=repo.FETCH_SECONDS)
                    repo.git("fetch", "--quiet", "--no-tags", "--prune", "origin", refspec,
                             folder=cache_dir, timeout=repo.FETCH_SECONDS, with_ssh=True)
                except BoardError as error:
                    kind, message = classify_git_error_info(error, self.url, self.branch)
                    raise GitSyncError(message, kind=kind) from None
        _save_repo_meta(self._cache_key, self.url, self.id, self.label)

    def sync(self):
        """설정 저장 전 원격 저장소·브랜치·폴더를 검증하고 로컬 캐시에 받는다."""
        try:
            self._fetch_into_cache()
        except GitSyncError as error:
            self._checked = False
            self.last_error = str(error)
            self.last_error_kind = error.kind
            raise
        self._checked = True
        self.last_error = None
        self.last_error_kind = None
        try:
            commit = repo.git("rev-parse", "--short=10", self.remote_ref, folder=self.root)
        except BoardError:
            raise BoardError(f"'{self.branch}' 브랜치의 커밋을 찾지 못했습니다.") from None
        if self.subdir and not self._has_tree(commit, self.subdir):
            raise BoardError(f"'{self.branch}' 브랜치에서 '{self.subdir}' 폴더를 찾지 못했습니다. 폴더 경로를 확인하세요.")
        return commit

    def fetch(self):
        try:
            self._fetch_into_cache()
            self._checked = True
            self.last_error = None
            self.last_error_kind = None
            return True
        except GitSyncError as error:
            self._checked = False
            self.last_error = str(error)
            self.last_error_kind = error.kind
            return False
        except BoardError as error:
            self._checked = False
            self.last_error = str(error)
            self.last_error_kind = "other"
            return False

    def latest(self):
        if not (self.root / "HEAD").is_file():
            return None
        try:
            commit = repo.git("rev-parse", "--short=10", self.remote_ref, folder=self.root)
        except BoardError:
            return None
        return {
            **repo.describe(commit, folder=self.root),
            "checked": self._checked,
            "branch": self.branch,
            "waiting": [],
            **({"fetch_error": self.last_error, "fetch_error_kind": self.last_error_kind} if self.last_error else {}),
        }

    def trial(self):
        raise BoardError("외부 Git 저장소는 시험 배포(--trial)를 지원하지 않습니다. 원격 브랜치에 푸시한 뒤 배포하세요.")

    def describe(self, commit_or_release):
        commit, _ = parse_release_id(commit_or_release)
        if not commit or not (self.root / "HEAD").is_file():
            return {"commit": commit or "", "subject": "(이 노트북에 없는 커밋)", "author": "", "date": ""}
        return repo.describe(commit, folder=self.root)

    def is_trial(self, commit_or_release):
        commit, _ = parse_release_id(commit_or_release)
        if not commit or not self._has_commit(commit):
            return False
        return not repo.succeeds("merge-base", "--is-ancestor", commit, self.remote_ref, folder=self.root)

    def changes(self, old_release_id, new_commit_or_release):
        """이전 릴리스와 새 커밋을 비교한다. 브랜치만 바뀌어도 같은 저장소·폴더면 커밋 차이를 보여 준다."""
        old_commit, old_src = parse_release_id(old_release_id)
        new_commit, new_src = parse_release_id(new_commit_or_release)
        target_id = new_src or self.id
        old_effective = effective_source_id(old_src)
        if old_effective != target_id:
            return {"same": False, "added": [], "removed": [], "target_changed": True,
                    "from_source": old_effective, "to_source": target_id,
                    "from_label": resolve_source_label(old_effective), "to_label": self.label}
        key = (str(self.root), target_id, old_commit, new_commit)
        if key in _changes_cache:
            cached = _changes_cache[key]
            return {"same": cached["same"], "added": list(cached["added"]), "removed": list(cached["removed"])}
        if not self._has_commit(old_commit) or not self._has_commit(new_commit):
            return {"same": False, "added": None, "removed": None}
        old_ok = self._has_tree(old_commit, self.subdir)
        new_ok = self._has_tree(new_commit, self.subdir)
        same = old_ok and new_ok and self._tree_hash(old_commit) == self._tree_hash(new_commit)
        if self.subdir:
            added = repo.subjects(f"{old_commit}..{new_commit}", self.subdir, folder=self.root)
            removed = repo.subjects(f"{new_commit}..{old_commit}", self.subdir, folder=self.root)
        else:
            added = repo.subjects(f"{old_commit}..{new_commit}", folder=self.root)
            removed = repo.subjects(f"{new_commit}..{old_commit}", folder=self.root)
        _changes_cache[key] = {"same": same, "added": tuple(added), "removed": tuple(removed)}
        return {"same": same, "added": added, "removed": removed}

    def _entry_path(self, filename):
        return f"{self.subdir}/{filename}" if self.subdir else filename

    def read_program(self, commit_or_release):
        """보드 환경 화면이 막히지 않도록 폴더·서비스·캐시 누락은 예외 대신 표시 필드로 돌려준다."""
        if not (self.root / "HEAD").is_file():
            return {"needs": [], "engine": None, "min_app": None, "not_fetched": True, "branch": self.branch}
        commit, _ = parse_release_id(commit_or_release)
        if not commit or not self._has_commit(commit):
            return {"needs": [], "engine": None, "min_app": None, "not_fetched": True, "branch": self.branch}
        if self.subdir and not self._has_tree(commit, self.subdir):
            return {"needs": [], "engine": None, "min_app": None, "missing": self.subdir, "branch": self.branch}
        program_path = self._entry_path("program.json")
        if self._has_blob(commit, program_path):
            try:
                text = repo.git("show", f"{commit}:{program_path}", folder=self.root)
                program = _parse_program_json(text, program_path)
            except BoardError as error:
                return {"needs": [], "engine": None, "min_app": None, "broken": str(error)}
        else:
            program = {"needs": [], "engine": None, "min_app": None}
        service_path = self._entry_path(SERVICE_FILE)
        if not self._has_blob(commit, service_path):
            program["missing_service"] = service_path
        return program

    def read_about(self, commit_or_release):
        commit, _ = parse_release_id(commit_or_release)
        if not commit or not self._has_commit(commit):
            return None
        try:
            return repo.git("show", f"{commit}:{self._entry_path('ABOUT.md')}", folder=self.root)
        except BoardError:
            return None

    def pack(self, commit_or_release):
        """배포 폴더(또는 저장소 전체)를 아카이브 내 'robot/' 아래로 묶는다. robot-infer.service가 없으면 막는다."""
        commit, _ = parse_release_id(commit_or_release)
        if not commit or not self._has_commit(commit):
            raise BoardError("배포할 커밋을 찾지 못했습니다. 원격 저장소를 다시 확인하세요.")
        if self.subdir and not self._has_tree(commit, self.subdir):
            raise BoardError(f"이 버전({commit[:7]})에는 {self.subdir} 폴더가 없습니다.")
        service_path = self._entry_path(SERVICE_FILE)
        if not self._has_blob(commit, service_path):
            raise BoardError(f"배포할 폴더에 {SERVICE_FILE}가 없습니다({service_path}). EdgeDeck 실행 틀을 폴더에 넣어 주세요.")
        archive_args = ["-c", "core.autocrlf=false", "archive", "--format=tar", commit]
        if self.subdir:
            archive_args.append(self.subdir)
        raw = repo.git(*archive_args, binary=True, folder=self.root)
        prefix = f"{self.subdir}/" if self.subdir else ""
        output = io.BytesIO()
        seen_dirs = set()
        with tarfile.open(fileobj=output, mode="w") as dst_tar:
            root_dir = tarfile.TarInfo("robot")
            root_dir.type = tarfile.DIRTYPE
            root_dir.mode = 0o755
            dst_tar.addfile(root_dir)
            seen_dirs.add("robot")
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as src_tar:
                for member in src_tar.getmembers():
                    if member.name == "pax_global_header":
                        continue
                    if prefix:
                        name = member.name.rstrip("/")
                        if name == self.subdir or not member.name.startswith(prefix):
                            continue
                        rel = member.name[len(prefix):].rstrip("/")
                    else:
                        rel = member.name.removeprefix("./").rstrip("/")
                    if not rel:
                        continue
                    dst_name = f"robot/{rel}"
                    if member.isdir():
                        if dst_name in seen_dirs:
                            continue
                        seen_dirs.add(dst_name)
                        info = copy.copy(member)
                        info.name = dst_name
                        dst_tar.addfile(info)
                        continue
                    _copy_tar_member(src_tar, dst_tar, member, dst_name, rel)
        return output.getvalue()
