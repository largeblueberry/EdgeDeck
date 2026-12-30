"""보드에 배포할 코드 소스(DeploySource)와 릴리스 식별자(release_id)를 다룬다.

앱 자신의 업데이트(repo.py)와 보드별 배포 대상(targets/jetson, targets/pi, 향후 외부 Git 저장소)을 분리한다.
보드의 릴리스 폴더 이름과 RELEASE 파일에는 '<커밋>-<대상>' 형식의 release_id를 쓰고,
Git에 묻기 전에는 반드시 parse_release_id()로 순수 커밋과 대상을 나눈다.
"""
import copy
import io
import json
import re
import tarfile
from abc import ABC, abstractmethod
from pathlib import Path

import repo
from errors import BoardError

DEFAULT_TARGET = "jetson"
BUILTIN_TARGETS = ("jetson", "pi")
TARGET_ROOT = "targets"
COMMON_DIR = f"{TARGET_ROOT}/common"
LEGACY_DIR = "robot"
RELEASE_ID_RE = re.compile(r"^[0-9a-zA-Z._-]+$")
TARGET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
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
    raise BoardError(f"지원하지 않는 배포 대상 종류입니다: {kind}")


def source_from_config(config, repo_dir=None):
    cfg = normalize_source_config(config)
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

    @property
    @abstractmethod
    def root(self) -> Path:
        """이 소스의 로컬 Git 저장소 폴더."""

    def release_id(self, commit):
        return make_release_id(commit, self.id)

    def describe_config(self):
        return {"id": self.id, "label": self.label, "paths": list(self.paths)}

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


class BuiltinTarget(DeploySource):
    """EdgeDeck 저장소 안의 targets/<target> (+ targets/common) 배포 대상."""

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
        return {"kind": "builtin", "target": self.id, "id": self.id, "label": self.label, "paths": list(self.paths)}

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
                    "from_source": old_effective, "to_source": target_id}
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
        paths = self._paths_at(commit)
        if not paths:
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
            for base_path in paths:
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
                        info = copy.copy(member)
                        info.name = dst_name
                        payload = src_tar.extractfile(member)
                        dst_tar.addfile(info, payload)
        return output.getvalue()
