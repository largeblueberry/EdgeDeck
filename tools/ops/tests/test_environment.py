"""다른 JetPack의 보드에서도 버전을 읽고, 정말 돌지 못할 때만 막는지 본다."""
import contextlib
import io
import json
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

OPS = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(OPS), str(OPS.parent / "board_check"), str(OPS.parent / "bench_app")]

import board
import board_check
import board_side
from environment import check_engine, check_needs, find_changes

JETPACK_5 = """installed\tlibcudnn8\t8.6.0.166-1
installed\tcuda-toolkit-11-4\t11.4.19-1
installed\tlibnvinfer8\t8.5.2-1+cuda11.4
installed\tlibnvinfer-bin\t8.5.2-1+cuda11.4
installed\tlibnvvpi2\t2.3.9
config-files\tlibnvvpi1\t1.2.3"""


class VersionsTest(unittest.TestCase):
    def setUp(self):
        board_check.installed_packages.cache_clear()
        self.addCleanup(board_check.installed_packages.cache_clear)

    def read(self, output, pattern):
        board_check.installed_packages.cache_clear()
        with patch.object(board_check, "run", return_value=output):
            return board_check.packages(pattern)

    def test_other_jetpack(self):
        self.assertEqual(self.read(JETPACK_5, r"libcudnn\d+(-cuda-\d+)?"), "8.6.0.166")
        self.assertEqual(self.read(JETPACK_5, board_check.TENSORRT), "8.5.2")
        self.assertEqual(self.read(JETPACK_5, r"libnvvpi\d+"), "2.3.9", "지운 패키지는 세지 않는다")

    def test_two_versions_are_both_shown(self):
        mixed = JETPACK_5.replace("libnvinfer-bin\t8.5.2", "libnvinfer-bin\t8.6.2")
        self.assertEqual(self.read(mixed, board_check.TENSORRT), "8.5.2, 8.6.2")

    def test_python_and_system_tensorrt_must_match(self):
        for python, expected in (("8.5.2", True), ("8.5.20", False), ("10.3.0", False)):
            board_check.installed_packages.cache_clear()
            with patch.object(board_check, "run", side_effect=lambda *command, **_: JETPACK_5 if command[0] == "dpkg-query" else python):
                self.assertEqual(board_check.check_tensorrt()[0], expected, python)


class EngineTest(unittest.TestCase):
    def check(self, made, now, found=True):
        result = check_engine({"found": found, "path": "~/a.engine", "tensorrt": made}, now)
        return result["ok"], result["blocks_deploy"]

    def test_only_what_tensorrt_rejects_blocks_deploy(self):
        self.assertEqual(self.check("10.3.0.30", "10.3.0.30"), (True, False))
        self.assertEqual(self.check("8.5.2.2", "8.5.2.2"), (True, False), "우리 팀과 다른 버전이어도 된다")
        self.assertEqual(self.check("10.3.0.30", "10.7.0.23"), (False, True))
        self.assertEqual(self.check("7.2.2.3", "7.2.3.4"), (False, True))
        self.assertEqual(self.check("10.3.0.30", "10.3.0.31"), (False, False))
        self.assertEqual(self.check(None, "10.3.0.30"), (True, False), "읽지 못한 것으로 막지 않는다")
        self.assertEqual(self.check("8.5.2.2", "8.5.2"), (True, False), "JetPack 5는 세 자리만 알려 준다")
        self.assertEqual(self.check("8.5.2.2", "8.6.2"), (False, True))
        self.assertEqual(self.check(None, "10.3.0.30", found=False), (False, True))

    def test_version_in_file(self):
        head = bytes.fromhex("66747274000000000100000000000000acbe8000000000000a03001e")  # 실제 엔진의 앞부분
        for content, expected in ((head + b"rest", "10.3.0.30"), (b"x" * 100, None), (b"ftrt", None)):
            with tempfile.TemporaryDirectory() as folder, open(Path(folder) / "a.engine", "wb") as file:
                file.write(content)
                file.flush()
                self.assertEqual(board_side.engine_version(file.name), expected)
        self.assertIsNone(board_side.engine_version("없는 파일"))


class OtherBoardTest(unittest.TestCase):
    def test_program_is_blocked_only_where_it_cannot_run(self):
        inference, sensor = {"needs": ["tensorrt"], "engine": "a"}, {"needs": [], "engine": None}
        result = [any(item["blocks_deploy"] for item in check_needs(program, {"jetson": jetson})) for program in (inference, sensor) for jetson in (True, False)]
        self.assertEqual(result, [False, True, False, False])

    def test_unknown_need_is_not_called_present(self):
        unknown, = check_needs({"needs": ["lidar"]}, {"jetson": True})
        self.assertEqual((unknown["ok"], unknown["blocks_deploy"]), (False, False))
        self.assertIn("lidar", unknown["value"])

    def test_serial_devices(self):
        """뽑히는 중이거나 이름이 깨진 장치 하나 때문에 나머지를 잃지 않는다."""
        with tempfile.TemporaryDirectory() as folder, patch.object(board_check, "TTY", Path(folder)):
            for name, product in (("ttyACM0", b"Arduino Uno\n"), ("ttyUSB0", b"CP2102 \xff"), ("ttyS0", b"x"), ("ttyUSB1", b"gone")):
                (Path(folder) / name / "device").mkdir(parents=True)
                (Path(folder) / name / "device/product").write_bytes(product)
            read = Path.read_text

            def unplugged(path, *args, **kwargs):
                if "ttyUSB1" in str(path):
                    raise OSError("뽑힘")
                return read(path, *args, **kwargs)
            with patch.object(Path, "read_text", unplugged):
                self.assertEqual(board_check.serial_devices(), "Arduino Uno, CP2102 \ufffd")

    def test_voltage_flags(self):
        """비트의 뜻은 라즈베리파이 문서의 get_throttled 표를 따른다."""
        for flags, ok in (("0x0", True), ("0x50005", False), ("0x50000", False), ("0x80000", True)):
            with patch.object(board_check, "run", return_value=f"throttled={flags}"):
                self.assertEqual(board_check.check_voltage()[0], ok, flags)


class DeployCommandTest(unittest.TestCase):
    def test_versions_survive_the_trip_to_the_board(self):
        versions = {"OpenCV": "4.8.0 (CPU만 사용)", "ROS 2": None, "이상한 값": "'; $(x) \""}
        app = {"number": "0.1.0", "commit": "b" * 40}
        self.send(["-", "deploy", "a" * 10, json.dumps(versions), json.dumps(app)]).assert_called_once_with("deploy", "a" * 10, versions=versions, app=app)

    def test_older_app_without_version_still_deploys(self):
        """앱 버전을 보내기 전의 노트북도 배포된다. 보드 기록에 앱 버전만 빠진다."""
        self.send(["-", "deploy", "a" * 10, "{}"]).assert_called_once_with("deploy", "a" * 10, versions={}, app=None)

    def send(self, arguments):
        sent = shlex.join(arguments)  # ops.py가 만드는 명령
        fake = type("Fcntl", (), {"LOCK_EX": 0, "LOCK_NB": 0, "flock": lambda *_: None})
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, fcntl=fake), patch.object(sys, "argv", shlex.split(sent)), \
                patch.object(board_side, "ROOT", Path(folder)), patch.object(board_side, "RELEASES", Path(folder) / "releases"), \
                patch.object(board_side, "activate", return_value={}) as activate, contextlib.redirect_stdout(io.StringIO()):
            board_side.main()
        return activate


class ChangesTest(unittest.TestCase):
    def test_drift(self):
        good = {"versions": {"numpy": "1.21.5", "ROS 2": None, "CUDA": "12.6.11", "예전 항목": "1"}}
        now = [{"name": "numpy", "value": "2.2.6"}, {"name": "ROS 2", "value": "Humble"}, {"name": "CUDA", "value": "12.6.11"},
               {"name": "새 항목", "value": "1"}]
        self.assertEqual([(item["name"], item["before"], item["after"]) for item in find_changes(good, now)],
                         [("numpy", "1.21.5", "2.2.6"), ("ROS 2", None, "Humble")])
        self.assertIsNone(find_changes(None, now))


class PowerModeTest(unittest.TestCase):
    def change(self, conf):
        """보드에 보낸 명령들."""
        sent = []

        def ssh(address, command, stdin=None, timeout=30):
            sent.append(command)
            return type("Result", (), {"stdout": conf if "nvpmodel.conf" in command else "", "stderr": "", "returncode": 0})()
        with patch.object(board, "_ssh", ssh), patch.object(board, "read_status", return_value={"mode": "25W", "busy": False}):
            try:
                board.change_power_mode("board", "25W", "secret")
            except board.BoardError:
                pass
        return [command for command in sent if "sudo" in command]

    def test_number_comes_from_the_board(self):
        self.assertIn("-m 3", self.change("< POWER_MODEL ID=1 NAME=7W >\n< POWER_MODEL ID=3 NAME=25W >")[0])
        self.assertEqual(self.change("# < POWER_MODEL ID=1 NAME=25W >\n< POWER_MODEL ID=1 NAME=7W >"), [])


if __name__ == "__main__":
    unittest.main()
