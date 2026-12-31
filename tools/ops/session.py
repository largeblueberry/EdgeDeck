"""지금 무엇을 보고 있나: 첫 화면(setup), 예시 보드(demo), 내 보드(board).

보드별 Ops를 풀(_pool)에 들고 있어 보드를 바꿔도 캐시가 섞이지 않고 다시 돌아올 때 유지된다.
프로그램을 다시 켜지 않고 세션을 바꾼다. 화면(web)은 요청마다 current()로 지금의 Ops를 받는다.
"""
from concurrent.futures import ThreadPoolExecutor
import threading

import store
from boards import SshBoard
from errors import BoardError
from ops import Ops
from sources import BUILTIN_TARGETS, default_source_config, normalize_source_config, source_from_config

SETUP, DEMO, BOARD = "setup", "demo", "board"
DEMO_BOARDS = (("demo-ok", "예시 Orin Nano (정상)", "ok"), ("demo-crash", "예시 Orin Nano (꺼짐)", "crash"))


class Session:
    def __init__(self, make_board=SshBoard, make_demo=None, make_source=source_from_config):
        self._lock = threading.Lock()
        self._make_board = make_board
        self._make_demo = make_demo
        self._make_source = make_source
        self._pool = {}
        self._demo_pool = {}
        self._demo_list = []
        self.mode, self.ops, self._active_key = SETUP, None, ""

    @classmethod
    def for_board(cls, address, **makers):
        session = cls(**makers)
        session.use_board(address, save=False)
        return session

    @classmethod
    def for_demo(cls, scene="ok", **makers):
        session = cls(**makers)
        session.use_demo(scene)
        return session

    @classmethod
    def from_settings(cls, **makers):
        """저장한 주소가 있으면 그 보드로, 없으면 첫 화면으로 시작한다."""
        session = cls(**makers)
        address = store.load_address()
        if address:
            session.use_board(address, save=False)
        return session

    def current(self):
        """(mode, Ops 또는 None). 첫 화면이면 Ops가 없다."""
        with self._lock:
            return self.mode, self.ops

    def snapshot(self):
        """(mode, Ops 또는 None, 주소)를 한 번에. 따로 읽으면 그사이 다른 창이 보드를 바꿀 수 있다."""
        with self._lock:
            return self.mode, self.ops, self._active_key

    def active_key(self):
        with self._lock:
            return self._active_key

    def list_boards(self):
        with self._lock:
            mode, active_key = self.mode, self._active_key
            demo_list = list(self._demo_list)
        if mode == DEMO:
            return [{"address": key, "label": label, "active": key == active_key, "demo": True, "paused": False,
                     "source": default_source_config()} for key, label in demo_list]
        saved = store.load_boards()
        active = active_key if mode == BOARD else store.load_address()
        return [{"address": item["address"], "label": item["label"], "active": item["address"] == active, "demo": False,
                 "paused": bool(item.get("paused")),
                 "source": (self._make_source(item["source"]).describe_config()
                            if "source" in item and item["source"] is not None else default_source_config())}
                for item in saved]

    def describe(self):
        with self._lock:
            mode, ops, active_key = self.mode, self.ops, self._active_key
            demo_list = dict(self._demo_list)
        if mode == DEMO:
            return {"mode": mode, "board": ops.board.name if ops else "", "address": active_key,
                    "label": demo_list.get(active_key, ""), "board_count": len(demo_list), "paused": False,
                    "source": ops.source.describe_config() if ops else default_source_config(),
                    "targets": list(BUILTIN_TARGETS)}
        saved = store.load_boards()
        entry = next((item for item in saved if item["address"] == active_key), None)
        source_cfg = (ops.source.describe_config() if ops
                      else (self._make_source(entry["source"]).describe_config()
                            if entry and "source" in entry and entry["source"] is not None else default_source_config()))
        return {"mode": mode, "board": ops.board.name if ops else "", "address": active_key or store.load_address(),
                "label": entry["label"] if entry else "", "board_count": len(saved), "paused": bool(entry and entry.get("paused")),
                "source": source_cfg, "targets": list(BUILTIN_TARGETS)}

    def is_paused(self, seen=None):
        """지금 보드(또는 snapshot으로 받아 둔 seen)의 연결을 사용자가 해제해 두었나. 해제한 보드에는 접속하지 않는다."""
        mode, _, address = seen or self.snapshot()
        return mode == BOARD and bool((store.find_board(address) or {}).get("paused"))

    def set_connected(self, address, connected):
        """보드를 목록에 둔 채 연결을 해제하거나 다시 연결한다. 보드에서 도는 프로그램은 건드리지 않는다."""
        with self._lock:
            if self.mode == DEMO:
                raise BoardError("예시 보드는 연결을 해제할 수 없습니다.")
        store.set_paused(address, not connected)
        return self.describe()

    def prepare_source(self, address, source):
        """새 배포 대상을 검증하고 외부 저장소면 먼저 로컬 캐시에 받는다. 저장소 잠금 밖에서 실행된다."""
        with self._lock:
            if self.mode == DEMO:
                raise BoardError("예시 보드는 배포 대상을 바꿀 수 없습니다.")
        if store.find_board(address) is None:
            raise BoardError("목록에 없는 보드입니다.")
        clean = normalize_source_config(source)
        new_source = self._make_source(clean)
        if getattr(new_source, "is_external", False):
            new_source.sync()
        return clean, new_source

    def apply_source(self, address, clean, new_source):
        """검증·동기화를 마친 배포 대상을 저장하고 열린 Ops의 source와 환경 캐시를 갱신한다."""
        with self._lock:
            if self.mode == DEMO:
                raise BoardError("예시 보드는 배포 대상을 바꿀 수 없습니다.")
        store.set_source(address, clean)
        with self._lock:
            existing = self._pool.get(address)
            if existing is not None:
                existing.source = new_source
                existing._report = None
        return self.describe()

    def set_source(self, address, source):
        """보드의 배포 대상을 바꾼다. 이미 열린 Ops의 source와 환경 캐시도 함께 갱신한다."""
        clean, new_source = self.prepare_source(address, source)
        return self.apply_source(address, clean, new_source)

    def use_setup(self):
        self._switch(SETUP, None, "")

    def _ensure_demos(self, scene):
        make = self._make_demo
        if make is None:
            from demo import DemoBoard  # 예시를 고를 때만 불러온다
            make = DemoBoard
        with self._lock:
            if self._demo_pool:
                return
            specs = DEMO_BOARDS if scene == "ok" else ((f"demo-{scene}", f"예시 보드 ({scene})", scene),)
            for key, label, kind in specs:
                board = make(kind)
                board.name = label
                self._demo_pool[key] = Ops(board)
                self._demo_list.append((key, label))

    def use_demo(self, scene="ok", address=None):
        self._ensure_demos(scene)
        with self._lock:
            key = address if address in self._demo_pool else self._demo_list[0][0]
            ops = self._demo_pool[key]
        self._switch(DEMO, ops, key)

    def _get_or_create_ops(self, address):
        with self._lock:
            existing = self._pool.get(address)
            if existing is not None:
                return existing
        created = Ops(self._make_board(address), self._make_source(store.get_source(address)))
        with self._lock:
            return self._pool.setdefault(address, created)

    def use_board(self, address, label=None, save=True):
        """주소를 저장하고 그 보드로 바꾼다. 주소가 틀리면 BoardError이고 아무것도 바꾸지 않는다."""
        address = (address or "").strip() if isinstance(address, str) else ""
        if not store.is_address(address):
            raise BoardError("주소는 '계정@주소' 형식으로 적어 주세요.")
        if save:
            store.save_board(address, label=label, activate=True)
        self._switch(BOARD, self._get_or_create_ops(address), address)

    def add_board(self, address, label="", *, select=False):
        """연결에 성공한 보드를 목록에 추가(또는 이름 변경)한다. label이 None이면 전에 붙인 이름을 지킨다. 첫 보드이거나 select가 참이면 바로 선택한다."""
        with self._lock:
            if self.mode == DEMO:
                raise BoardError("예시 화면에서는 보드를 추가할 수 없습니다.")
            was_setup = self.mode == SETUP
        entry = store.save_board(address, label=label, activate=select)
        if entry.pop("paused", False):  # 해제해 둔 보드를 다시 추가했다. 연결하겠다는 뜻이다
            store.set_paused(entry["address"], False)
        if select or was_setup:
            self.use_board(entry["address"], save=False)
        return entry

    def remove_board(self, address):
        """보드를 목록에서 빼고 캐시를 버린다. 선택 중이던 보드면 남은 첫 보드 또는 첫 화면으로 옮긴다."""
        with self._lock:
            if self.mode == DEMO:
                raise BoardError("예시 보드는 삭제할 수 없습니다.")
            was_active = self._active_key == address
            self._pool.pop(address, None)
        next_active = store.remove_board(address)
        if was_active:
            if next_active:
                self.use_board(next_active, save=False)
            else:
                self.use_setup()
        return self.describe()

    def overview(self):
        """등록된 모든 보드의 가벼운 연결·실행 상태를 병렬로 모아 돌려준다."""
        boards = self.list_boards()
        if not boards:
            return []
        with self._lock:
            mode = self.mode
            demo_pool = dict(self._demo_pool)

        def probe(item):
            address, label, source = item["address"], item["label"], item["source"]
            if item["paused"]:  # 사용자가 해제했다. 접속하지 않는다
                return {"address": address, "label": label, "active": item["active"], "source": source, "reachable": False, "paused": True,
                        "level": "idle", "summary": "연결 해제됨", "detail": "", "current": None, "running": False, "jetson": None, "demo": False}
            ops = demo_pool[address] if mode == DEMO else self._get_or_create_ops(address)
            try:
                brief = ops.read_brief()
                return {**brief, "address": address, "label": label, "active": item["active"], "source": source}
            except BoardError as error:
                return {"address": address, "label": label, "active": item["active"], "source": source, "reachable": False,
                        "level": "bad", "summary": "연결 안 됨", "detail": str(error),
                        "current": None, "running": False, "jetson": None, "demo": mode == DEMO}
            except Exception as error:  # 보드 하나의 예상 못 한 답 때문에 다른 보드까지 안 보이면 안 된다
                return {"address": address, "label": label, "active": item["active"], "source": source, "reachable": True,
                        "level": "bad", "summary": "상태를 읽지 못했습니다", "detail": f"{type(error).__name__}: {error}",
                        "current": None, "running": False, "jetson": None, "demo": mode == DEMO}

        with ThreadPoolExecutor(max_workers=min(8, len(boards))) as pool:
            return list(pool.map(probe, boards))

    def _switch(self, mode, ops, key):
        with self._lock:
            self.mode, self.ops, self._active_key = mode, ops, key
