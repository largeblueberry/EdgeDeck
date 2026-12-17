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


if __name__ == "__main__":
    unittest.main()
