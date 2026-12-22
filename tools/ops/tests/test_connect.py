"""보드 연결: 창이 필요한 때만 열고, 실패하면 아무것도 저장하지 않고, 있는 SSH 키를 지키는지 본다. 진짜 보드에는 접속하지 않는다."""
import base64
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import connect
from errors import BoardError, Unreachable


def answer(code, out="", error=""):
    return subprocess.CompletedProcess([], code, out.encode(), error.encode())


class ProbeTest(unittest.TestCase):
    def probe(self, result):
        with patch.object(connect, "run_ssh", side_effect=[result]):
            return connect.probe("me@192.168.0.10")

    def test_what_is_left_to_do(self):
        facts = "host=pi\nmodel=Raspberry Pi 4\n"
        cases = [(answer(0, facts), "ready"), (answer(10, facts), "setup"), (answer(3), "failed"),
                 (answer(255, error="me@x: Permission denied (publickey,password)."), "key"),
                 (answer(255, error="Host key verification failed."), "key"),
                 (Unreachable("답 없음"), "failed"), (answer(127, error="sh: not found"), "failed")]
        for result, state in cases:
            self.assertEqual(self.probe(result)["state"], state, result)
        self.assertEqual(self.probe(cases[0][0])["host"], "pi")

    def test_reason_is_known_before_a_window_opens(self):
        for error, expected in (("@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @\nHost key verification failed.", "다른 보드"),
                                ("ssh: Could not resolve hostname x: No such host is known.", "이름"),
                                ("Connection refused", "켜지는 중"), ("Connection closed by 1.2.3.4 port 22", "1분"), ("timed out", "전원")):
            found = self.probe(answer(255, error=error))
            self.assertEqual(found["state"], "failed", error)
            self.assertIn(expected, found["message"])


class ConnectorTest(unittest.TestCase):
    def connect(self, state, result=None, window_ends=True):
        """창이 result를 남기고 끝난 것처럼 한다. result가 None이면 사용자가 창을 닫은 것이다."""
        session, opened = MagicMock(), []
        session.current.return_value = ("board", None)

        def show(address, file, has_key):
            opened.append(has_key)
            if result:
                connect.write_result(file, result)
            return MagicMock(poll=lambda: 0 if window_ends else None)
        connector = connect.Connector(session, look=lambda _: {"state": state, "message": "이유", "host": "pi", "model": ""}, show=show, wait=0.01)
        connector.start(" me@192.168.0.10 ")
        for _ in range(300):
            if not connector.read()["running"]:
                break
            time.sleep(0.01)
        return connector.read(), opened, session.add_board.call_args_list

    def test_ready_board_opens_no_window(self):
        state, opened, saved = self.connect("ready")
        self.assertEqual((state["state"], opened, len(saved)), ("done", [], 1))

    def test_saved_once_when_the_window_succeeds(self):
        for result, count in (("done", 1), ("partial", 1), ("failed", 0)):
            state, opened, saved = self.connect("key", {"state": result, "message": "끝"})
            self.assertEqual((state["state"], state["message"], opened, len(saved)), (result, "끝", [False], count))

    def test_result_is_shown_while_the_window_waits_for_enter(self):
        self.assertEqual(self.connect("setup", {"state": "failed", "message": "끝"}, window_ends=False)[0]["message"], "끝")

    def test_closed_window_saves_nothing(self):
        state, opened, saved = self.connect("setup")
        self.assertEqual((state["state"], state["message"], opened, saved), ("failed", connect.CANCELLED, [True], []))

    def test_unreachable_board_saves_nothing(self):
        state, opened, saved = self.connect("failed")
        self.assertEqual((state["message"], opened, saved), ("이유", [], []))


class WindowTest(unittest.TestCase):
    def set_up(self, code, after="ready", passphrase=False):
        found = {"state": after, "message": "이유", "host": "pi", "model": "Raspberry Pi 4"}
        with patch.object(connect, "ask_board", return_value=code), patch.object(connect, "probe", return_value=found) as probe, \
                patch.object(connect, "ensure_key", return_value="ssh-ed25519 AAAA me"), patch.object(connect, "key_has_passphrase", return_value=passphrase):
            return connect.set_up("me@192.168.0.10", False), probe.called

    def test_every_ending_has_a_reason(self):
        self.assertEqual(self.set_up(0)[0], {"state": "done", "message": "pi · Raspberry Pi 4 연결했습니다."})
        self.assertEqual(self.set_up(2, "setup")[0]["state"], "partial")
        self.assertEqual(self.set_up(3)[0]["message"], connect.UNSUPPORTED)
        self.assertIn("암호", self.set_up(0, "key", passphrase=True)[0]["message"])
        self.assertIn("받지 않습니다", self.set_up(0, "key")[0]["message"])

    def test_wrong_password_does_not_try_again(self):
        result, looked = self.set_up(255)
        self.assertEqual((result["state"], looked), ("failed", False), "인증 실패가 더 쌓이면 보드가 노트북을 잠시 막는다")

    def test_quick_failure_is_tried_again_but_a_person_is_not_asked_twice(self):
        for seconds, tries in ((0.1, 3), (5, 1)):
            clock = iter(range(100))
            with patch.object(connect.subprocess, "run", return_value=answer(255)) as run, \
                    patch.object(connect.time, "monotonic", lambda: next(clock) * seconds):
                connect.ask_board("me@192.168.0.10", "x")
            self.assertEqual(run.call_count, tries)

    def test_script_reaches_the_board_whole(self):
        command = connect.setup_command("ssh-ed25519 AAAA it's me")
        packed = re.search(r"echo (\S+) \|", command).group(1)
        self.assertEqual(base64.b64decode(packed), connect.script())
        self.assertNotIn(b"\r", connect.script())
        self.assertLess(len(command), 8000)


class KeyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / ".ssh"

    def test_makes_one_key_and_keeps_it(self):
        made = connect.ensure_key(self.folder)
        private = (self.folder / "id_ed25519").read_bytes()
        self.assertTrue(made.startswith("ssh-ed25519 "))
        self.assertEqual(connect.ensure_key(self.folder), made)
        (self.folder / "id_ed25519.pub").unlink()
        self.assertEqual(connect.ensure_key(self.folder).split()[:2], made.split()[:2], "공개키만 없으면 되살린다")
        self.assertEqual((self.folder / "id_ed25519").read_bytes(), private)

    def test_does_not_replace_a_lonely_public_key(self):
        self.folder.mkdir()
        (self.folder / "id_ed25519.pub").write_text("ssh-ed25519 AAAA old")
        with self.assertRaises(BoardError):
            connect.ensure_key(self.folder)
        self.assertEqual((self.folder / "id_ed25519.pub").read_text(), "ssh-ed25519 AAAA old")


if __name__ == "__main__":
    unittest.main()
