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



class AddressTest(unittest.TestCase):
    """주소를 잘못 적었을 때 앱 안에서 고칠 수 있어야 한다. 실제 주소 파일은 건드리지 않는다."""

    def setUp(self):
        import threading
        from unittest.mock import patch
        self.saved, self.restarted = [], []
        patcher = patch.object(web, "save_address", self.fake_save)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = web.Server(("127.0.0.1", 0), None)
        port = self.server.server_port
        self.server.RequestHandlerClass = web.make_handler("old@192.168.0.1", port, web.Job(), web.OpenPages(), lambda: self.restarted.append(1))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{port}/api/address"

    def fake_save(self, address):
        from board import BoardError
        if address.startswith("-") or "@" not in address:
            raise BoardError("주소는 '계정@주소' 형식으로 적어 주세요.")
        self.saved.append(address)

    def post(self, body, header=True):
        import json
        import urllib.error
        import urllib.request
        request = urllib.request.Request(self.url, json.dumps(body).encode(), {"X-Ops": "1"} if header else {}, method="POST")
        try:
            return urllib.request.urlopen(request).status
        except urllib.error.HTTPError as error:
            return error.code

    def test_new_address_is_saved_and_the_app_restarts(self):
        self.assertEqual(self.post({"address": " me@192.168.0.11 "}), 202)
        self.assertEqual(self.saved, ["me@192.168.0.11"])
        import time
        for _ in range(50):  # 답을 보낸 뒤에 다시 켠다. 화면이 답을 받기 전에 꺼지면 안 되기 때문이다
            if self.restarted:
                break
            time.sleep(0.02)
        self.assertEqual(self.restarted, [1])

    def test_back_to_first_screen(self):
        import os
        self.url = self.url.replace("/api/address", "/api/first-screen")
        self.addCleanup(os.environ.pop, web.FIRST_SCREEN, None)
        self.assertEqual(self.post({}), 202)
        self.assertEqual(os.environ.get(web.FIRST_SCREEN), "1", "다시 켜지는 프로그램이 이어받는다")

    def test_wrong_address_is_refused_without_restart(self):
        self.assertEqual(self.post({"address": "-oProxyCommand=x"}), 400)
        self.assertEqual(self.post({"address": "me@192.168.0.11"}, header=False), 403, "다른 웹사이트는 바꿀 수 없다")
        self.assertEqual((self.saved, self.restarted), ([], []))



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
