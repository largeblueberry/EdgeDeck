"""처음 켤 때의 화면. 가짜 브라우저로 고르고, 실제 보드 주소 파일은 건드리지 않는다."""
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ops  # noqa: F401  board 모듈의 경로를 더한다
import start
import board


class StartTest(unittest.TestCase):
    def test_second_start_screen_is_not_opened(self):
        """첫 화면이 떠 있는 동안 아이콘을 또 누르면 포트가 이미 쓰이고 있다. 실행기는 열린 창을 앞으로 가져온다."""
        import socket
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            with self.assertRaises(OSError):
                start.ask(lambda url: None, "http://127.0.0.1:8091", port=taken.getsockname()[1])

    def test_start_screen_tells_its_name_and_opens_without_token(self):
        """예시 화면의 "첫 화면으로"는 같은 주소를 다시 연다. 그 주소에서 첫 화면이 답하는지 이름으로 안다."""
        import json
        seen = []

        def look(url):
            base = url.rsplit("/", 1)[0]
            try:
                seen.append(json.load(urllib.request.urlopen(base + "/api/name"))["name"])
                seen.append(urllib.request.urlopen(base + "/").read().decode())
                urllib.request.urlopen(base + "/", urllib.parse.urlencode({"choice": "demo"}).encode())
            except urllib.error.HTTPError as error:
                seen.append(f"post without token {error.code}")

        with tempfile.TemporaryDirectory() as folder, patch.object(board, "CONFIG", Path(folder) / "local.json"), patch.object(start, "WAIT_SECONDS", 2):
            self.assertIsNone(start.ask(lambda url: threading.Thread(target=look, args=(url,)).start(), "http://127.0.0.1:8091"))
        self.assertEqual(seen[0], "jetson-ops-start")
        self.assertIn("둘러보기", seen[1])
        self.assertEqual(seen[2], "post without token 404", "고르는 요청은 token 주소로만 받는다")

    def test_closed_window_stops_waiting(self):
        """창을 닫았는데 30분 동안 남아 있으면 설치 파일이 "실행 중"이라며 지우기를 막는다."""
        import time

        def open_once(url):
            threading.Thread(target=lambda: urllib.request.urlopen(url).read()).start()  # 한 번 열고 닫은 창

        with tempfile.TemporaryDirectory() as folder, patch.object(board, "CONFIG", Path(folder) / "local.json"), \
                patch.object(start, "GONE_SECONDS", 0.5):
            began = time.monotonic()
            self.assertIsNone(start.ask(open_once, "http://127.0.0.1:8091"))
            self.assertLess(time.monotonic() - began, 5)

    def test_port_is_opened_again_after_bad_address(self):
        """어떤 PC에서는 포트를 열다 WinError 10014가 난다. 쉬었다 다시 열면 열린다."""
        tries = []
        real = start.HTTPServer.__init__

        def flaky(server, *args, **kwargs):
            tries.append(1)
            if len(tries) < 3:
                error = OSError("bad address")
                error.winerror = 10014
                raise error
            real(server, *args, **kwargs)

        with patch.object(start.HTTPServer, "__init__", flaky), patch.object(start.Server, "RETRY_SECONDS", 0):
            with start.Server(("127.0.0.1", 0), start.BaseHTTPRequestHandler) as server:
                self.assertTrue(server.server_port)
        self.assertEqual(len(tries), 3)

    def test_both_screens_count_as_this_app(self):
        """첫 화면이 떠 있을 때 아이콘을 또 누르면 다른 프로그램이 아니라 이 앱으로 알아본다."""
        import web
        self.assertEqual(web.START_NAME, start.NAME)

    def test_only_the_launcher_demo_can_go_back(self):
        """demo.py로 직접 연 예시 화면에는 돌아갈 첫 화면이 없다."""
        import importlib.util
        import demo
        import web
        # pretend()는 ops의 보드 통신과 web의 함수 둘을 바꿔 둔다. 시험이 끝나면 모두 되돌린다
        for undo in (patch.dict(vars(ops)), patch.dict(vars(web))):
            undo.start()
            self.addCleanup(undo.stop)
        spec = importlib.util.spec_from_file_location("launch", Path(__file__).resolve().parent.parent / "launch.pyw",
                                                      loader=importlib.machinery.SourceFileLoader("launch", str(Path(__file__).resolve().parent.parent / "launch.pyw")))
        launch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launch)
        demo.pretend()
        self.assertNotIn("first_screen", web.read_state("demo"))
        with patch.dict("os.environ"):
            launch.serve_demo(lambda *args, **kwargs: None)
        self.assertTrue(web.read_state("demo")["first_screen"])

    def choose(self, *forms):
        """forms를 차례로 보내고, (돌려받은 값, 받은 화면들, 저장된 주소)를 준다."""
        pages = []

        def browser(url):
            def go():
                pages.append(urllib.request.urlopen(url).read().decode())
                try:
                    urllib.request.urlopen(url.rsplit("/", 1)[0] + "/wrong-token")
                except urllib.error.HTTPError as error:
                    pages.append(f"wrong {error.code}")
                for form in forms:
                    pages.append(urllib.request.urlopen(url, urllib.parse.urlencode(form).encode()).read().decode())
            threading.Thread(target=go).start()

        with tempfile.TemporaryDirectory() as folder, patch.object(board, "CONFIG", Path(folder) / "local.json"):
            result = start.ask(browser, "http://127.0.0.1:8091")
            saved = board.load_address()
        return result, pages, saved

    def test_demo(self):
        result, pages, saved = self.choose({"choice": "demo"})
        self.assertEqual(result, ("demo", None))
        self.assertIn("둘러보기", pages[0])
        self.assertEqual(pages[1], "wrong 404", "다른 주소로는 열리지 않는다")
        self.assertIn("http://127.0.0.1:8091/", pages[-1], "같은 창이 본 화면으로 넘어간다")
        self.assertEqual(saved, "", "주소를 저장하지 않는다")

    def test_wrong_address_is_asked_again(self):
        result, pages, saved = self.choose({"choice": "board", "address": "-oProxyCommand=x"}, {"choice": "board", "address": "me@192.168.0.10"})
        self.assertEqual(result, ("board", "me@192.168.0.10"))
        self.assertIn("형식", pages[2], "ssh 옵션처럼 보이는 주소는 받지 않고 이유를 보여 준다")
        self.assertIn("-oProxyCommand=x", pages[2], "적은 것을 지우지 않는다")
        self.assertEqual(saved, "me@192.168.0.10")



if __name__ == "__main__":
    unittest.main()
