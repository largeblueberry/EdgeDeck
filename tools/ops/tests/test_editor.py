"""VS Code로 보드를 여는 명령. 진짜 VS Code와 보드는 쓰지 않는다."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import boards
import editor
from errors import BoardError, Unreachable

CODE = Path("C:/VS Code/Code.exe")


class EditorTest(unittest.TestCase):
    def setUp(self):
        self.ran = []
        self.found, self.extension, self.home = CODE, True, "/home/me"
        for patcher in (patch.object(editor, "launch", self.ran.append),
                        patch.object(editor, "find_editor", lambda: self.found),
                        patch.object(editor, "has_remote_ssh", lambda: self.extension),
                        patch.object(boards.SshBoard, "text", lambda *_: (0, self.home, ""))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.board = boards.SshBoard("me@192.168.0.10")

    def test_opens_the_home_folder(self):
        self.board.open_editor()
        self.assertEqual(self.ran, [[str(CODE), "--folder-uri", "vscode-remote://ssh-remote+me@192.168.0.10/home/me"]])

    def test_odd_folder_name_stays_inside_the_address(self):
        self.home = '/home/a b"&calc?#'
        self.board.open_editor()
        self.assertTrue(self.ran[0][2].endswith("/home/a%20b%22%26calc%3F%23"), self.ran)

    def test_unreadable_home_opens_nothing(self):
        self.home = ""
        self.assertRaises(BoardError, self.board.open_editor)
        self.assertEqual(self.ran, [])

    def test_missing_vscode_says_where_to_get_it(self):
        self.found = None
        with self.assertRaisesRegex(BoardError, editor.HOME_PAGE):
            self.board.open_editor()
        self.assertEqual(self.ran, [])

    def test_missing_extension_opens_its_install_page(self):
        self.extension = False
        with self.assertRaisesRegex(BoardError, "Remote - SSH"):
            self.board.open_editor()
        self.assertEqual(self.ran, [[str(CODE), "--open-url", "--", "vscode:extension/ms-vscode-remote.remote-ssh"]])

    def test_board_that_is_off_opens_nothing(self):
        with patch.object(boards.SshBoard, "text", side_effect=Unreachable("꺼짐")):
            self.assertRaises(Unreachable, self.board.open_editor)
        self.assertEqual(self.ran, [])


class ExtensionListTest(unittest.TestCase):
    def check(self, text):
        with tempfile.TemporaryDirectory() as folder:
            if text is not None:
                Path(folder, "extensions.json").write_text(text, encoding="utf-8")
            return editor.has_remote_ssh(Path(folder))

    def test_reads_the_list(self):
        item = lambda name: json.dumps([{"identifier": {"id": name}}])
        self.assertTrue(self.check(item("ms-vscode-remote.remote-ssh")))
        self.assertFalse(self.check(item("ms-vscode-remote.remote-ssh-edit")), "이름이 비슷한 다른 확장이다")
        self.assertFalse(self.check(None))

    def test_unknown_format_does_not_block(self):
        self.assertTrue(self.check("{"))
        self.assertTrue(self.check('["새 형식"]'))


if __name__ == "__main__":
    unittest.main()
