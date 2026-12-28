"""다른 JetPack의 보드에서도 버전을 읽고, 정말 돌지 못할 때만 막는지 본다."""
import contextlib
import io
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

OPS = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(OPS), str(OPS.parent / "board_check")]

import board_check
import boards
import board_side
from environment import check_engine, check_linger, check_logs, check_needs, find_changes, plain_fix
from explain import explain_now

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


    def test_heat_flags(self):
        for flags, ok in (("0x0", True), ("0x8", False), ("0x80000", False), ("0x50005", True)):
            with patch.object(board_check, "run", return_value=f"throttled={flags}"):
                self.assertEqual(board_check.check_heat()[0], ok, flags)

    def test_packages_in_virtual_environments(self):
        """파이는 추론 패키지를 가상환경에 둔다. 시스템만 보면 있는데 없다고 말한다."""
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for venv, package in (("sensor-venv", "onnxruntime-1.32.0"), ("venvs/coral", "tflite_runtime-2.14.0"), ("venvs/coral", "flask-3.0")):
                (home / venv / "lib/python3.13/site-packages" / f"{package}.dist-info").mkdir(parents=True)
                (home / venv / "pyvenv.cfg").touch()
            self.assertEqual(board_check.venv_packages(home), "onnxruntime 1.32.0 (sensor-venv), tflite_runtime 2.14.0 (venvs/coral)")


class NowTest(unittest.TestCase):
    """메모리와 온도를 "얼마나 남았고 괜찮은가"로 말한다."""

    def now(self, used=0.9, celsius=59.9, jetson=False, disk_ok=True):
        infos = [{"name": "메모리", "value": "", "used_gb": used, "total_gb": 3.7}, {"name": "온도", "value": "", "celsius": celsius},
                 {"name": "저장 공간", "value": "", "used_gb": 25.0, "total_gb": 58.0}]
        return {item["name"]: item for item in explain_now(infos, [{"name": "저장 공간", "ok": disk_ok}], jetson)}

    def test_says_what_is_left_and_whether_it_is_fine(self):
        now = self.now()
        self.assertEqual([now[name]["value"] for name in ("메모리", "저장 공간", "온도")], ["2.8 GB 남음", "33 GB 남음", "60 °C"])
        self.assertTrue(all(item["ok"] and 0 <= item["meter"] <= 1 for item in now.values()))

    def test_warns_by_the_limit_of_each_board(self):
        self.assertFalse(self.now(used=3.4)["메모리"]["ok"])
        self.assertFalse(self.now(disk_ok=False)["저장 공간"]["ok"], "점검과 다른 말을 하지 않는다")
        self.assertFalse(self.now(celsius=78)["온도"]["ok"])
        self.assertTrue(self.now(celsius=78, jetson=True)["온도"]["ok"])

    def test_leaves_out_what_could_not_be_read(self):
        self.assertEqual(explain_now([{"name": "온도", "value": "확인 실패: x"}], [], False), [])

    def test_real_readings_have_numbers(self):
        disk = board_check.read_disk()
        self.assertGreater(disk["total_gb"], disk["used_gb"])

    def test_command_mark_never_reaches_a_sentence(self):
        self.assertEqual(plain_fix("켜세요.\n$ sudo timedatectl set-ntp true"), "켜세요. sudo timedatectl set-ntp true")

    def test_prepare_button_only_when_it_helps(self):
        self.assertTrue(check_linger(False)["prepare"])
        self.assertFalse(check_linger(True)["prepare"])
        self.assertEqual([item["prepare"] for item in check_logs(False)], [True])
        self.assertEqual(check_logs(None), [], "확인하지 못한 것을 꺼졌다고 하지 않는다")

    def test_the_last_log_setting_wins(self):
        def kept(text, code=0):
            with patch.object(board_side.subprocess, "run", return_value=subprocess.CompletedProcess([], code, text, "")):
                return board_side.keeps_logs()
        self.assertFalse(kept("[Journal]\n#Storage=auto\n# /usr/lib/40-rpi.conf\nStorage=volatile\n"))
        self.assertTrue(kept("Storage=volatile\n# /etc/90-edgedeck.conf\nStorage=persistent\n"))
        self.assertIsNone(kept("", 1))


class CameraTest(unittest.TestCase):
    """카메라는 늘 꽂아 두지 않는다. 없는 것과 고장 난 것을 구분한다."""

    def collect(self, cameras, photo=None, config="camera_auto_detect=1\n", tools=True):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "config.txt"
            file.write_text(config)
            which = lambda name: name if tools or name == "vcgencmd" else None
            with patch.object(board_check, "PI_CONFIG", (file,)), patch.object(board_check.shutil, "which", which), \
                    patch.object(board_check, "find_cameras", return_value=cameras), patch.object(board_check, "take_photo", side_effect=photo):
                return {step["name"]: step for step in board_check.collect_camera()["steps"]}

    def test_no_camera_is_not_a_fault(self):
        steps = self.collect([])
        self.assertEqual([step["ok"] for step in steps.values()], [True, True, None])

    def test_not_ready_for_a_camera(self):
        steps = self.collect([], config="#camera_auto_detect=1\n", tools=False)
        self.assertEqual([step["ok"] for step in steps.values()], [False, False, None])
        self.assertTrue(board_check.pi_camera_setting("camera_auto_detect=0\n dtoverlay=imx219\n"))

    def test_photo_and_reason_when_it_fails(self):
        camera = [{"kind": "pi", "name": "imx219", "id": "0"}]
        self.assertEqual(self.collect(camera, [b"\xff\xd8x"])["사진 찍기"]["photo"], "/9h4")
        for error, expected in (("Device or resource busy", "다른 프로그램"), ("timeout", "영상이 오지 않습니다"), ("No module named 'cv2'", "OpenCV"), ("", "이유를 알 수 없음")):
            step = self.collect(camera, RuntimeError(error))["사진 찍기"]
            self.assertFalse(step["ok"])
            self.assertIn(expected, step["value"])

    def test_usb_camera_is_found_when_the_ribbon_tool_fails(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(board_check, "V4L", Path(folder)), \
                patch.object(board_check.shutil, "which", return_value="x"), patch.object(board_check, "run", side_effect=RuntimeError("libcamera")):
            with self.assertRaises(RuntimeError, msg="확인하지 못한 것을 없음이라고 하지 않는다"):
                board_check.find_cameras()
            device = Path(folder) / "video0"
            (device / "device/usb").mkdir(parents=True)
            (device / "name").write_text("C270\n")
            (device / "index").write_text("0\n")
            real = Path.resolve
            with patch.object(Path, "resolve", lambda path, *a: real(path, *a) / "usb1" if path.name == "device" else real(path, *a)):
                self.assertEqual([camera["name"] for camera in board_check.find_cameras()], ["C270"])

    def test_list_from_the_tool(self):
        text = ("Available cameras\n-----------------\n0 : imx219 [3280x2464 10-bit RGGB] (/base/soc/i2c0mux/i2c@1/imx219@10)\n"
                "    Modes: 'SRGGB10_CSI2P' : 640x480 [206.65 fps - (1000, 752)/1280x960 crop]\n"
                "1 : HD [1920x1080] (/base/scb/pcie@7d500000/pci@0,0/usb@0,0-1.4:1.0-046d:0825)\n")
        self.assertEqual(board_check.parse_pi_cameras(text), [{"kind": "pi", "name": "imx219", "id": "0"}])
        self.assertEqual(board_check.parse_pi_cameras("No cameras available!"), [])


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

        def text(command, stdin=None, timeout=30):
            sent.append(command)
            return 0, conf if "nvpmodel.conf" in command else "", ""
        board = boards.SshBoard("board")
        with patch.object(board, "text", text), patch.object(board, "power_mode", return_value=("25W", False)):
            try:
                board.change_power_mode("25W", "secret")
            except boards.BoardError:
                pass
        return [command for command in sent if "sudo" in command]

    def test_number_comes_from_the_board(self):
        self.assertIn("-m 3", self.change("< POWER_MODEL ID=1 NAME=7W >\n< POWER_MODEL ID=3 NAME=25W >")[0])
        self.assertEqual(self.change("# < POWER_MODEL ID=1 NAME=25W >\n< POWER_MODEL ID=1 NAME=7W >"), [])


if __name__ == "__main__":
    unittest.main()
