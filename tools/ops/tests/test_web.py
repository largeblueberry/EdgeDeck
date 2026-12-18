"""화면이 모두 닫혔을 때만 꺼지는지 본다."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import web


class FaqTest(unittest.TestCase):
    def test_every_question_has_an_answer(self):
        faq = web.read_faq()
        self.assertGreater(len(faq), 3)
        for item in faq:
            self.assertTrue(item["question"] and item["answer"], item)


class OpenPagesTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        patcher = patch.object(web.time, "monotonic", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pages = web.OpenPages()

    def test_waits_for_the_first_page(self):
        self.assertFalse(self.pages.all_closed())
        self.now += web.FIRST_OPEN_SECONDS
        self.assertTrue(self.pages.all_closed())

    def test_stays_while_one_of_two_pages_is_open(self):
        with self.pages:
            with self.pages:
                pass
            self.now += 3600
            self.assertFalse(self.pages.all_closed())
        self.now += web.CLOSE_SECONDS
        self.assertTrue(self.pages.all_closed())

    def test_refresh_does_not_close(self):
        with self.pages:
            pass
        self.now += web.CLOSE_SECONDS - 1
        with self.pages:
            self.now += 3600
            self.assertFalse(self.pages.all_closed())



class SessionTest(unittest.TestCase):
    """첫 화면, 예시, 내 보드 사이를 프로그램을 다시 켜지 않고 옮긴다. 진짜 보드와 실제 설정 파일은 쓰지 않는다."""

    def setUp(self):
        import os
        import tempfile
        import threading
        from unittest.mock import MagicMock, patch

        import boards
        import session
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        import store
        for patcher in (patch.dict(os.environ, {"JETSON_OPS_DATA": folder.name}), patch.object(store, "legacy_files", lambda: [])):
            patcher.start()  # 실제 설정과 저장소의 예전 주소 파일을 읽지도 쓰지도 않는다
            self.addCleanup(patcher.stop)
        self.made, self.restarted = [], []

        def make_board(address):
            board = MagicMock(spec=boards.Board)
            board.name, board.demo = address, False
            self.made.append(address)
            return board

        def make_demo(scene):
            board = MagicMock(spec=boards.Board)
            board.name, board.demo = "예시 보드", True
            return board

        self.session = session.Session(make_board=make_board, make_demo=make_demo)
        self.job = web.Job()
        self.server = web.Server(("127.0.0.1", 0), None)
        port = self.server.server_port
        self.server.RequestHandlerClass = web.make_handler(self.session, port, self.job, web.OpenPages(), lambda: self.restarted.append(1))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{port}"

    def request(self, path, body=None, header=True):
        import json
        import urllib.error
        import urllib.request
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data, {"X-Ops": "1"} if header else {}, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_first_screen_has_no_board(self):
        status, body = self.request("/api/state")
        self.assertEqual((status, body["setup"]), (409, True), "화면은 이 답을 받으면 첫 화면을 보여 준다")
        self.assertEqual(self.request("/api/session")[1]["mode"], "setup")

    def test_demo_and_back_without_restart(self):
        self.assertEqual(self.request("/api/session", {"mode": "demo"})[1]["mode"], "demo")
        self.assertEqual(self.session.current()[0], "demo")
        self.assertEqual(self.request("/api/session", {"mode": "setup"})[1]["mode"], "setup")
        self.assertEqual(self.restarted, [], "화면을 바꾸려고 프로그램을 다시 켜지 않는다")

    def test_new_address_is_saved_and_used_at_once(self):
        import store
        status, body = self.request("/api/session", {"mode": "board", "address": " me@192.168.0.11 "})
        self.assertEqual((status, body["mode"], body["board"]), (200, "board", "me@192.168.0.11"))
        self.assertEqual(store.load_address(), "me@192.168.0.11")
        self.assertEqual(self.made, ["me@192.168.0.11"])
        self.assertEqual(self.restarted, [])

    def test_wrong_address_changes_nothing(self):
        import store
        self.request("/api/session", {"mode": "demo"})
        self.assertEqual(self.request("/api/session", {"mode": "board", "address": "-oProxyCommand=x"})[0], 400)
        self.assertEqual(self.request("/api/session", {"mode": "board", "address": "me@192.168.0.11"}, header=False)[0], 403,
                         "다른 웹사이트는 바꿀 수 없다")
        self.assertEqual((self.session.current()[0], store.load_address(), self.made), ("demo", "", []))

    def test_session_switch_clears_finished_job(self):
        """옛 보드에서 끝난 배포 결과가 새 보드로 바꾼 뒤 새로고침 때 뜨면 안 된다."""
        import time
        self.request("/api/session", {"mode": "demo"})
        self.job.start(lambda say: {"action": "stop", "commit": "a" * 10, "ok": True})
        for _ in range(50):
            if not self.job.read()["running"]:
                break
            time.sleep(0.02)
        self.assertEqual(self.request("/api/job")[1]["ok"], True)
        self.request("/api/session", {"mode": "board", "address": "me@192.168.0.11"})
        job = self.request("/api/job")[1]
        self.assertEqual((job["ok"], job["message"]), (None, ""))

    def test_delete_run_endpoint(self):
        self.assertEqual(self.request("/api/delete-run", {"run": "20261218-100000-aaaa"})[0], 409, "첫 화면에서는 지울 보드가 없다")
        self.request("/api/session", {"mode": "board", "address": "me@192.168.0.11"})
        _, current_ops = self.session.current()
        current_ops.board.call.return_value = {"ok": True, "deleted": "20261218-100000-aaaa"}
        self.assertEqual(self.request("/api/delete-run", {"run": "20261218-100000-aaaa"}, header=False)[0], 403,
                         "다른 웹사이트는 지울 수 없다")
        self.assertEqual(self.request("/api/delete-run", {"run": "../bad"})[0], 400)
        status, body = self.request("/api/delete-run", {"run": "20261218-100000-aaaa"})
        self.assertEqual((status, body), (200, {"ok": True, "deleted": "20261218-100000-aaaa"}))
        args, kwargs = current_ops.board.call.call_args
        self.assertEqual((args[0], args[1], kwargs["timeout"]), ("delete-run", "20261218-100000-aaaa", 30))
        self.assertTrue(args[2], "지운 사람(또는 노트북 이름)이 함께 넘어간다")


class BundledPythonTest(unittest.TestCase):
    """설치 파일의 Python은 실행한 파일의 폴더를 모듈 경로에 넣지 않는다(python314._pth). -I가 같은 조건을 만든다.

    Jetson Ops가 새 프로그램으로 여는 파일은 이 조건에서도 이웃 모듈을 불러와야 한다.
    """

    def test_lab_finds_its_modules(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, "-I", "-c", "import runpy, sys; runpy.run_path(sys.argv[1], run_name='check')", str(web.LAB)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
