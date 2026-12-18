"""설정을 읽고 쓴다. 지금은 보드 주소 하나다. 비밀번호는 어디에도 저장하지 않는다.

데이터를 잃지 않는 것이 먼저다:
- 쓸 때는 옆에 새 파일을 다 쓴 뒤 한 번에 바꿔 끼운다. 쓰는 중에 꺼져도 반쯤 쓴 settings.json이 남지 않는다.
- 읽을 수 없는 파일은 덮어쓰지 않고 옆으로 옮겨 둔다(settings.json.broken).
- 예전 위치(앱 코드 폴더 안)의 주소는 처음 읽을 때 옮겨 온다. 원본은 지우지 않는다.
"""
import json
import os
import re
import time

import paths
from errors import BoardError

FORMAT = 1  # 파일 모양이 바뀌면 올리고 읽을 때 옮긴다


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


def load():
    """{"board": 주소}. 저장한 것이 없으면 빈 dict."""
    data = _read(paths.settings())
    if data is not None:
        return data
    for old in legacy_files():
        found = _read_legacy(old)
        if found:
            save(board=found)
            return {"format": FORMAT, "board": found}
    return {}


def _read_legacy(path):
    try:
        address = json.loads(path.read_text(encoding="utf-8-sig")).get("board", "")
    except (OSError, ValueError, AttributeError):
        return ""
    return address if is_address(address) else ""


def save(**changes):
    write_whole(paths.settings(), json.dumps({**load_raw(), **changes, "format": FORMAT}, ensure_ascii=False, indent=2))


def load_raw():
    """옮겨 오기 없이 지금 파일만 읽는다. save가 쓴다."""
    return _read(paths.settings()) or {}


def is_address(address):
    # ssh 옵션으로 읽힐 수 있는 값(-로 시작)이나 공백을 막는다
    return isinstance(address, str) and bool(re.fullmatch(r"[\w.]+[\w.-]*(@[\w.][\w.-]*)?", address))


def load_address():
    return load().get("board", "")


def save_address(address):
    if not is_address(address):
        raise BoardError("주소는 '계정@주소' 형식으로 적어 주세요.")
    save(board=address)
