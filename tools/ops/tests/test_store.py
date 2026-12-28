"""사용자 데이터는 앱 코드 폴더 밖에 두고, 잃지 않는다. 실제 데이터 폴더와 저장소의 예전 파일은 쓰지 않는다."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import paths
import store


class StoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "data"
        self.old = Path(folder.name) / "old-local.json"  # 예전에 앱 폴더 안에 두던 주소 파일 대신
        for patcher in (patch.dict(os.environ, {paths.DATA_ENV: str(self.data)}), patch.object(store, "legacy_files", lambda: [self.old])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_data_is_outside_the_app(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\a\AppData\Local"}):
            os.environ.pop(paths.DATA_ENV)
            data = paths.data()
        self.assertEqual(data, Path(r"C:\Users\a\AppData\Local") / "Jetson Ops")
        self.assertFalse(data.is_relative_to(paths.CODE))

    def test_save_and_load(self):
        self.assertEqual(store.load_address(), "")
        store.save_address("me@192.168.0.10")
        self.assertEqual(store.load_address(), "me@192.168.0.10")
        self.assertEqual(json.loads(paths.settings().read_text(encoding="utf-8"))["format"], store.FORMAT)
        self.assertEqual(list(paths.settings().parent.glob("*.tmp")), [], "다 쓴 임시 파일은 남지 않는다")

    def test_wrong_address_is_not_saved(self):
        for wrong in ("-oProxyCommand=x", "me@a b", ""):
            with self.assertRaises(store.BoardError, msg=wrong):
                store.save_address(wrong)
        self.assertFalse(paths.settings().exists())

    def test_half_written_file_is_kept_aside_not_overwritten(self):
        paths.settings().parent.mkdir(parents=True)
        paths.settings().write_text('{"board": "me@192.168', encoding="utf-8")  # 쓰다가 꺼진 파일
        self.assertEqual(store.load_address(), "")
        kept = list(paths.settings().parent.glob("settings.json.broken-*"))
        self.assertEqual(len(kept), 1, "읽을 수 없는 파일은 지우지 않고 옆에 둔다")
        self.assertEqual(kept[0].read_text(encoding="utf-8"), '{"board": "me@192.168')

    def test_old_address_is_moved_in_once_and_the_old_file_stays(self):
        self.old.write_text(json.dumps({"board": "old@192.168.0.9"}), encoding="utf-8")
        self.assertEqual(store.load_address(), "old@192.168.0.9")
        self.assertTrue(paths.settings().exists())
        self.assertTrue(self.old.exists(), "원본은 지우지 않는다")
        store.save_address("new@192.168.0.10")
        self.assertEqual(store.load_address(), "new@192.168.0.10", "옮긴 뒤에는 예전 파일을 다시 읽지 않는다")

    def test_file_saved_by_notepad_is_read(self):
        """메모장과 PowerShell 5.1은 UTF-8 파일 맨 앞에 BOM을 붙인다. 그래도 주소를 잃지 않는다."""
        self.old.write_bytes(b"\xef\xbb\xbf" + json.dumps({"board": "old@192.168.0.9"}).encode())
        self.assertEqual(store.load_address(), "old@192.168.0.9")
        paths.settings().write_bytes(b"\xef\xbb\xbf" + json.dumps({"board": "me@192.168.0.10"}).encode())
        self.assertEqual(store.load_address(), "me@192.168.0.10")

    def test_bad_old_address_is_not_moved(self):
        self.old.write_text(json.dumps({"board": "-oProxyCommand=x"}), encoding="utf-8")
        self.assertEqual(store.load_address(), "")

    def test_format_1_is_normalized_to_board_list(self):
        paths.settings().parent.mkdir(parents=True)
        paths.settings().write_text(json.dumps({"format": 1, "board": "me@192.168.0.10"}), encoding="utf-8")
        self.assertEqual(store.load_boards(), [{"address": "me@192.168.0.10", "label": ""}])
        self.assertEqual(store.load_address(), "me@192.168.0.10")

    def test_disconnected_board_stays_in_the_list(self):
        store.save_board("dev@192.168.0.50", "Orin Nano")
        store.save_board("pi@192.168.0.51", "Pi 4", activate=False)
        store.set_paused("dev@192.168.0.50", True)
        store.save_board("dev@192.168.0.50", "새 이름")  # 이름을 바꾸거나 다시 골라도 해제한 채로 둔다
        self.assertEqual(store.load_boards(), [{"address": "dev@192.168.0.50", "label": "새 이름", "paused": True},
                                               {"address": "pi@192.168.0.51", "label": "Pi 4"}])
        store.set_paused("dev@192.168.0.50", False)
        self.assertNotIn("paused", store.find_board("dev@192.168.0.50"))
        with self.assertRaises(store.BoardError):
            store.set_paused("none@192.168.0.52", True)

    def test_multiple_boards_add_preserve_label_and_remove(self):
        store.save_board("dev@192.168.0.50", "Orin Nano")
        store.save_board("pi@192.168.0.51", "라즈베리파이", activate=False)
        self.assertEqual(store.load_address(), "dev@192.168.0.50")
        self.assertEqual(store.load_boards(), [
            {"address": "dev@192.168.0.50", "label": "Orin Nano"},
            {"address": "pi@192.168.0.51", "label": "라즈베리파이"},
        ])
        store.save_address("pi@192.168.0.51")  # 다시 선택해도 기존 이름을 지우지 않는다
        self.assertEqual(store.find_board("pi@192.168.0.51")["label"], "라즈베리파이")
        self.assertEqual(store.remove_board("pi@192.168.0.51"), "dev@192.168.0.50")
        self.assertEqual(store.remove_board("dev@192.168.0.50"), "")
        self.assertEqual(store.load_boards(), [])


class DevDataTest(unittest.TestCase):
    def test_dev_app_never_changes_the_real_settings(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("launch", str(Path(__file__).resolve().parent.parent / "launch.pyw"))
        launch = importlib.util.module_from_spec(importlib.util.spec_from_loader("launch", loader))
        loader.exec_module(launch)
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"LOCALAPPDATA": folder}):
            os.environ.pop(paths.DATA_ENV, None)
            launch.separate_dev_data(launch.PORT)
            self.assertNotIn(paths.DATA_ENV, os.environ, "정식 앱은 그대로다")
            store.save_board("me@192.168.0.10", "정식")
            real = paths.settings().read_text(encoding="utf-8")

            launch.separate_dev_data(8093)
            self.assertEqual(store.load_address(), "me@192.168.0.10", "처음에는 보드 목록을 가져온다")
            store.save_board("dev@192.168.0.11", "시험")
            os.environ.pop(paths.DATA_ENV)
            self.assertEqual(paths.settings().read_text(encoding="utf-8"), real)

            launch.separate_dev_data(8093)
            self.assertEqual(store.load_address(), "dev@192.168.0.11", "다음에 켜도 시험용 설정을 덮어쓰지 않는다")


if __name__ == "__main__":
    unittest.main()
