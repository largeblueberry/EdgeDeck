"""보드 없이 노트북에서 돈다: python -m unittest discover targets/jetson/tests"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

JETSON = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(JETSON))
sys.path.insert(0, str(JETSON.parent / "common"))

import board_state
from board_state import BoardState
from clock import FakeClock
from event_log import EventLog, create_run, remove_old_runs
from infer_node import run


class RobotTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.logs = Path(temporary.name)
        self.clock = FakeClock(mono=100.0, wall=1_700_000_000.0)

    def open_log(self):
        folder = create_run(self.logs, self.clock, "abcd1234")
        log = EventLog(folder, "infer", self.clock, host="jetson", boot="abcd1234")
        self.addCleanup(log.close)
        self.log = log
        return log, folder / "infer.jsonl"

    def read(self, path):
        self.log.flush()  # 다른 스레드가 쓰므로 다 쓸 때까지 기다린다
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def run_for(self, log, seconds, infer_seconds, fps=10):
        """추론 한 번이 infer_seconds 걸리는 것처럼 돌린다."""
        end = self.clock.mono() + seconds

        def infer():
            self.clock.advance(infer_seconds)
            return infer_seconds * 1000
        return run(infer, log, self.clock, fps, lambda: "SIGTERM" if self.clock.mono() >= end else None)

    def test_start_is_on_disk_when_write_returns(self):
        log, path = self.open_log()
        log.write("start", release="abc")
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((record["host"], record["boot"], record["node"], record["seq"]), ("jetson", "abcd1234", "infer", 0))
        self.assertEqual((record["mono"], record["ts"], record["event"]), (100.0, 1_700_000_000.0, "start"))

    def test_slow_disk_does_not_hold_up_inference(self):
        """실제로 있었던 일: 저장이 길어지는 동안 기록 한 줄을 쓰려던 추론 스레드가 함께 멈춰 장면을 놓쳤다."""
        log, path = self.open_log()
        saving, finish = threading.Event(), threading.Event()
        with mock.patch("event_log.os.fsync", lambda _: (saving.set(), finish.wait(5))):
            log.write("alive")
            self.assertTrue(saving.wait(5))
            before = time.monotonic()
            for _ in range(100):
                log.write("frame")
            self.assertLess(time.monotonic() - before, 1)
            finish.set()
            log.flush()
        self.assertEqual([r["seq"] for r in self.read(path)], list(range(101)))

    def test_full_disk_stops_the_program(self):
        log, _ = self.open_log()
        with mock.patch("event_log.os.fsync", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                log.write("start")
        with self.assertRaises(OSError):
            log.write("frame")

    def test_seq_has_no_gap(self):
        log, path = self.open_log()
        self.run_for(log, seconds=3, infer_seconds=0.01)
        records = self.read(path)
        self.assertEqual([r["seq"] for r in records], list(range(len(records))))

    def test_alive_every_second(self):
        log, path = self.open_log()
        self.run_for(log, seconds=5, infer_seconds=0.01)
        times = [r["mono"] for r in self.read(path) if r["event"] == "alive"]
        self.assertGreaterEqual(len(times), 4)
        for before, after in zip(times, times[1:]):
            self.assertLess(after - before, 1.2)

    def test_alive_carries_board_state(self):
        log, path = self.open_log()
        self.clock.advance(1)
        end = self.clock.mono() + 2
        run(lambda: self.clock.advance(0.01) or 10.0, log, self.clock, 10,
            lambda: "SIGTERM" if self.clock.mono() >= end else None, lambda: {"temp_c": 45.5})
        self.assertEqual({r["temp_c"] for r in self.read(path) if r["event"] == "alive"}, {45.5})

    def test_unreadable_board_state_is_left_out(self):
        state = BoardState()  # 노트북에는 보드의 파일이 없다
        self.assertEqual(state.read(), {})

    def test_one_broken_sensor_does_not_hide_the_others(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(board_state, "THERMAL", Path(folder)):
            for number, content in enumerate((b"\xff\xfe", b"cpu-thermal\n", b"gpu-thermal\n")):
                zone = Path(folder) / f"thermal_zone{number}"
                zone.mkdir()
                (zone / "type").write_bytes(content)
            (Path(folder) / "thermal_zone3").mkdir()  # type을 읽을 수 없다
            self.assertEqual(board_state.find_hottest_zone().parent.name, "thermal_zone1")

    def test_slow_inference_skips_instead_of_falling_behind(self):
        log, path = self.open_log()
        self.run_for(log, seconds=5, infer_seconds=0.15)  # 0.1초마다 돌아야 하는데 0.15초 걸린다
        records = self.read(path)
        alive = [r for r in records if r["event"] == "alive"][-1]
        self.assertGreater(alive["skipped"], 0)
        starts = [r["mono"] - 0.15 for r in records if r["event"] == "frame"]
        for before, after in zip(starts, starts[1:]):
            self.assertAlmostEqual(after - before, 0.2, places=3)

    def test_stop_reason_is_returned(self):
        log, _ = self.open_log()
        self.assertEqual(self.run_for(log, seconds=1, infer_seconds=0.01), "SIGTERM")

    def test_same_second_gets_different_folder(self):
        first = create_run(self.logs, self.clock, "abcd1234")
        second = create_run(self.logs, self.clock, "abcd1234")
        self.assertNotEqual(first, second)

    def test_old_runs_are_removed_first_and_current_is_kept(self):
        folders = []
        for index in range(3):
            folder = self.logs / f"run{index}"
            folder.mkdir()
            (folder / "infer.jsonl").write_bytes(b"x" * 100)
            os.utime(folder / "infer.jsonl", (1000 + index, 1000 + index))
            folders.append(folder)
        other = self.logs / "notes"
        other.mkdir()
        remove_old_runs(self.logs, keep=folders[0], max_bytes=100)
        self.assertEqual([folder.exists() for folder in folders], [True, False, True])
        self.assertTrue(other.exists(), "우리가 만들지 않은 폴더는 건드리지 않는다")


if __name__ == "__main__":
    unittest.main()
