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
    def choose(self, *forms):
        """forms를 차례로 보내고, (돌려받은 값, 마지막 화면)을 준다."""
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
