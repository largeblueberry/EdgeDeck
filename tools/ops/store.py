"""설정을 읽고 쓴다. 여러 보드 목록과 지금 선택한 보드 주소를 저장한다. 비밀번호는 어디에도 저장하지 않는다.

데이터를 잃지 않는 것이 먼저다:
- 쓸 때는 옆에 새 파일을 다 쓴 뒤 한 번에 바꿔 끼운다. 쓰는 중에 꺼져도 반쯤 쓴 settings.json이 남지 않는다.
- 읽을 수 없는 파일은 덮어쓰지 않고 옆으로 옮겨 둔다(settings.json.broken).
- 예전 위치(앱 코드 폴더 안)와 예전 형식(format 1)은 처음 읽을 때 옮겨 온다. 원본은 지우지 않는다.
"""
import json
import os
import re
import threading
import time

import paths
from errors import BoardError
from sources import default_source_config, normalize_source_config

FORMAT = 3  # 1: board 하나, 2: boards 목록 + 지금 선택한 board, 3: 보드별 배포 대상(source) 추가
_lock = threading.RLock()  # 동시에 두 요청이 설정을 고칠 때 한쪽이 덮어쓰지 않게 막는다


def legacy_files():
    """예전에 주소를 두던 곳. 저장소의 실험 앱 폴더, 설치 파일이 예전 설치본에서 옮겨 둔 사본."""
    return [paths.CODE / "tools" / "bench_app" / "local.json", paths.data() / "legacy-local.json"]


def write_whole(path, text):
    """다 쓴 뒤 바꿔 끼운다. os.replace는 같은 폴더 안에서 한 번에 일어난다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):  # 읽을 수 없다. 다음 저장이 덮어쓰지 않게 옮겨 둔다
        try:
            os.replace(path, path.with_name(f"{path.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}"))
        except OSError:
            pass
        return None
    return data


def _normalize_source_entry(raw):
    """저장된 source 필드가 유효하면 표준 dict를 돌려준다. 읽지 못하는 값은 없애지 않고 그대로 보존한다."""
    if raw is None:
        return None
    try:
        return normalize_source_config(raw)
    except BoardError:
        return raw


def _normalize(data):
    """format 1({"board": 주소}), format 2, format 3({"board", "boards": [..., "source"]})을 같은 모양으로 맞춘다."""
    boards, seen = [], set()
    raw_boards = data.get("boards") if isinstance(data.get("boards"), list) else []
    for item in raw_boards:
        if not isinstance(item, dict):
            continue
        address = str(item.get("address") or "").strip()
        if not is_address(address) or address in seen:
            continue
        seen.add(address)
        source = _normalize_source_entry(item.get("source"))
        boards.append({"address": address, "label": str(item.get("label") or "").strip()[:40],
                       **({"paused": True} if item.get("paused") is True else {}),
                       **({"source": source} if source is not None else {})})
    active = str(data.get("board") or "").strip()
    if is_address(active) and active not in seen:
        boards.insert(0, {"address": active, "label": ""})
        seen.add(active)
    if active not in seen:
        active = boards[0]["address"] if boards else ""
    return {"format": FORMAT, "board": active, "boards": boards}


def load():
    """{"format": 2, "board": 활성 주소, "boards": [{"address", "label"}]}."""
    with _lock:
        data = _read(paths.settings())
        if data is not None:
            return _normalize(data)
        for old in legacy_files():
            found = _read_legacy(old)
            if found:
                save_board(found)
                return {"format": FORMAT, "board": found, "boards": [{"address": found, "label": ""}]}
        return {"format": FORMAT, "board": "", "boards": []}


def _read_legacy(path):
    try:
        address = json.loads(path.read_text(encoding="utf-8-sig")).get("board", "")
    except (OSError, ValueError, AttributeError):
        return ""
    return address if is_address(address) else ""


def save(**changes):
    with _lock:
        write_whole(paths.settings(), json.dumps({**load_raw(), **changes, "format": FORMAT}, ensure_ascii=False, indent=2))


def load_raw():
    """옮겨 오기 없이 지금 파일만 읽는다. save가 쓴다."""
    return _read(paths.settings()) or {}


def is_address(address):
    # ssh 옵션으로 읽힐 수 있는 값(-로 시작)이나 공백을 막는다
    return isinstance(address, str) and bool(re.fullmatch(r"[\w.]+[\w.-]*(@[\w.][\w.-]*)?", address))


def load_address():
    return load().get("board", "")


def load_boards():
    return list(load().get("boards", []))


def find_board(address):
    return next((item for item in load_boards() if item["address"] == address), None)


def save_board(address, label=None, *, activate=True):
    """보드를 목록에 넣거나 이름을 바꾼다. label이 None이면 기존 이름을 유지한다."""
    address = (address or "").strip() if isinstance(address, str) else ""
    if not is_address(address):
        raise BoardError("주소는 '계정@주소' 형식으로 적어 주세요.")
    clean_label = None if label is None else str(label).strip()[:40]
    with _lock:
        current = _normalize(load_raw())
        boards = list(current["boards"])
        existing = next((item for item in boards if item["address"] == address), None)
        if existing:
            if clean_label is not None:
                existing["label"] = clean_label
            entry = existing
        else:
            entry = {"address": address, "label": clean_label or ""}
            boards.append(entry)
        active = address if activate or not current["board"] else current["board"]
        write_whole(paths.settings(), json.dumps({"format": FORMAT, "board": active, "boards": boards}, ensure_ascii=False, indent=2))
        return dict(entry)


def set_paused(address, paused):
    """보드를 목록에 둔 채 연결만 끊거나 다시 잇는다. 앱을 다시 켜도 유지된다."""
    with _lock:
        current = _normalize(load_raw())
        entry = next((item for item in current["boards"] if item["address"] == address), None)
        if entry is None:
            raise BoardError("목록에 없는 보드입니다.")
        entry.pop("paused", None)
        if paused:
            entry["paused"] = True
        write_whole(paths.settings(), json.dumps(current, ensure_ascii=False, indent=2))


def get_source(address):
    """보드의 배포 소스 설정. 지정하지 않은 보드(format 1·2 포함)는 기본 jetson 대상을 돌려준다.

    읽지 못하는 외부 설정이 저장되어 있으면 jetson으로 바꾸지 않고 그대로 돌려주어 배포를 막게 한다.
    """
    entry = find_board(address)
    if entry and "source" in entry and entry["source"] is not None:
        raw = entry["source"]
        return dict(raw) if isinstance(raw, dict) else raw
    return default_source_config()


def set_source(address, source):
    """보드의 배포 소스 설정을 저장한다. None이면 기본값으로 되돌린다."""
    clean = None if source is None else normalize_source_config(source)
    with _lock:
        current = _normalize(load_raw())
        entry = next((item for item in current["boards"] if item["address"] == address), None)
        if entry is None:
            raise BoardError("목록에 없는 보드입니다.")
        entry.pop("source", None)
        if clean is not None:
            entry["source"] = clean
        write_whole(paths.settings(), json.dumps(current, ensure_ascii=False, indent=2))
        return dict(clean) if clean is not None else default_source_config()


def remove_board(address):
    """보드를 목록에서 뺀다. 지금 선택한 보드였으면 남은 첫 보드로 옮기고, 없으면 빈 글자를 돌려준다."""
    with _lock:
        current = _normalize(load_raw())
        boards = [item for item in current["boards"] if item["address"] != address]
        active = current["board"] if any(item["address"] == current["board"] for item in boards) else (boards[0]["address"] if boards else "")
        write_whole(paths.settings(), json.dumps({"format": FORMAT, "board": active, "boards": boards}, ensure_ascii=False, indent=2))
        return active


def save_address(address):
    save_board(address, label=None, activate=True)
