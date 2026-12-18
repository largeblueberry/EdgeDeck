"""지금 무엇을 보고 있나: 첫 화면(setup), 예시 보드(demo), 내 보드(board).

바꿀 때 프로그램을 다시 켜지 않는다. 새 보드로 새 Ops를 만들어 끼운다. 보드에 딸린 캐시는 옛 Ops와 함께 버려진다.
화면(web)은 요청마다 current()로 지금의 Ops를 받는다. 바꾸는 사이에 시작한 요청은 옛 Ops로 끝까지 간다.
"""
import threading

import store
from boards import SshBoard
from errors import BoardError
from ops import Ops

SETUP, DEMO, BOARD = "setup", "demo", "board"


class Session:
    def __init__(self, make_board=SshBoard, make_demo=None):
        self._lock = threading.Lock()
        self._make_board = make_board
        self._make_demo = make_demo
        self.mode, self.ops = SETUP, None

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

    def describe(self):
        mode, ops = self.current()
        return {"mode": mode, "board": ops.board.name if ops else "", "address": store.load_address()}

    def use_setup(self):
        self._switch(SETUP, None)

    def use_demo(self, scene="ok"):
        make = self._make_demo
        if make is None:
            from demo import DemoBoard  # 예시를 고를 때만 불러온다
            make = DemoBoard
        self._switch(DEMO, Ops(make(scene)))

    def use_board(self, address, save=True):
        """주소를 저장하고 그 보드로 바꾼다. 주소가 틀리면 BoardError이고 아무것도 바꾸지 않는다."""
        address = (address or "").strip()
        if not store.is_address(address):
            raise BoardError("주소는 '계정@주소' 형식으로 적어 주세요.")
        if save:
            store.save_address(address)
        self._switch(BOARD, Ops(self._make_board(address)))

    def _switch(self, mode, ops):
        with self._lock:
            self.mode, self.ops = mode, ops
