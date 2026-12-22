"""실험실이 보드 종류에 맞게 재고 읽는지 본다. 진짜 보드에 접속하지 않는다."""
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(TOOLS / "bench_app"), str(TOOLS / "ops"), str(TOOLS / "bench")]

import bench
import bench_cpu
import measure
import share
from errors import BoardError

PI = {"measured_at": "2026-12-22T15:00:00+09:00", "model": "yolo26n", "precision": "fp32", "seconds": 30, "target_fps": None, "cpu_load_cores": 0,
      "board": {"ok": True, "모델": "Raspberry Pi 4 Model B Rev 1.5"},
      "measured": {"mean_ms": 105.2, "p99_ms": 130.0, "max_ms": 150.1, "throughput_fps": 9.5, "input": "1x3x320x320", "skipped_frames": 0,
                   "cpu_mhz_mean": 1800, "temp_c_start": 55.0, "temp_c_max": 71.2, "cpu_pct_idle": 4, "slowed_by": [],
                   "timeline": [{"from_s": 0, "mean_ms": 105.0, "p99_ms": 130.0, "temp_c_max": 71.2, "cpu_mhz_mean": 1800, "cpu_pct": 99}] * 2}}


def answering(output, code=0, error=""):
    return patch.object(measure.SshBoard, "text", lambda *_, **__: (code, output, error))


class StatusTest(unittest.TestCase):
    def test_raspberry_pi(self):
        with answering("MODEL=Raspberry Pi 4 Model B Rev 1.5\nMODE=\nTEMP=59400\n"):
            self.assertEqual(measure.read_status("a@b"), {"board": "Raspberry Pi 4", "jetson": False, "mode": "", "temp_c": 59.4, "busy": False})

    def test_jetson(self):
        with answering("MODEL=NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super\nJETSON=1\nMODE=NV Power Mode: 25W\nTEMP=48000\nBUSY=1\n"):
            self.assertEqual(measure.read_status("a@b"), {"board": "Jetson", "jetson": True, "mode": "25W", "temp_c": 48.0, "busy": True})

    def test_unknown_answer_is_an_error(self):
        with answering("", 1, "bash: 오류"):
            self.assertRaises(BoardError, measure.read_status, "a@b")

    def test_own_models_come_first(self):
        with answering("./a/z.onnx\n./models/y.onnx\n./models/yolo (1).onnx\n"):
            self.assertEqual(measure.find_models("a@b"), ["models/y.onnx", "models/yolo (1).onnx", "a/z.onnx"])


class RunTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.dict(os.environ, {"JETSON_OPS_DATA": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_result_is_saved_and_shown(self):
        with answering("알림\n" + json.dumps(PI)):
            measure.run_bench("a@b", False, "models/yolo26n.onnx", 0, 0, 30)
        mine = next(item for item in measure.load_results() if item["board"] == "Raspberry Pi 4")
        self.assertEqual((mine["model"], mine["fps"], mine["clock"], mine["power"], mine["slowed"], mine["mode"]),
                         ("yolo26n FP32 320x320", "9.5", "1800", "안 잼", "없음", "-"))
        page = share.make_page([mine], "제목", "").read_text(encoding="utf-8")
        self.assertIn("안 잼", page)
        self.assertNotIn("a@b", page)

    def test_failure_tells_the_reason_and_saves_nothing(self):
        with answering("", 1, "이 보드에 추론을 돌릴 onnxruntime이 없습니다."):
            with self.assertRaisesRegex(BoardError, "onnxruntime"):
                measure.run_bench("a@b", False, "m.onnx", 0, 0, 30)
        with answering("글자뿐"):
            self.assertRaises(BoardError, measure.run_bench, "a@b", False, "m.onnx", 0, 0, 30)
        self.assertEqual(list(Path(os.environ["JETSON_OPS_DATA"], "results").iterdir()), [])

    def test_scripts_keep_the_folders_bench_expects(self):
        with tarfile.open(fileobj=io.BytesIO(measure.pack_scripts())) as packed:
            self.assertEqual(sorted(packed.getnames()), ["bench/bench.py", "bench/bench_cpu.py", "board_check/board_check.py"])


class SummaryTest(unittest.TestCase):
    def test_team_results_from_jetson_still_read(self):
        files = list(measure.TEAM_RESULTS.glob("*.json"))
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"JETSON_OPS_DATA": folder}):
            results = measure.load_results()
        self.assertEqual(len(results), len(files))
        for item in results:
            self.assertEqual(item["board"], "Jetson")
            self.assertTrue(item["model"].endswith("640x640"), item["model"])

    def test_other_programs_are_written_in_the_condition(self):
        busy = {**PI, "measured": {**PI["measured"], "cpu_pct_idle": 40, "slowed_by": ["발열"]}}
        self.assertEqual(measure.summarize(busy)["condition"], "최대 속도 (다른 일 40%)")
        self.assertEqual(measure.summarize(busy)["slowed"], "발열")


class BenchTest(unittest.TestCase):
    def test_limits(self):
        explain = bench_cpu.explain_limits
        self.assertEqual(explain(0, 0, [0, 0]), [])
        self.assertIsNone(explain(None, None, [None]), "읽지 못한 것과 없었던 것은 다르다")
        self.assertEqual(explain(0x50000, 0x50000, [0]), [], "재기 전의 일은 이번 결과가 아니다")
        self.assertEqual(explain(0, 0x80000, [0]), ["발열"], "1초 사이에 지나가도 놓치지 않는다")
        self.assertEqual(explain(0x50000, 0x50000, [0x50005]), ["전압 부족", "발열"])

    def test_timeline_uses_what_the_board_has(self):
        runs = [(second, 10.0) for second in range(60)]
        for extra in ({"cpu_mhz": 1800}, {"gpu_mhz": 1020, "power_w": 7.0}):
            rows = bench.to_timeline(runs, [(second, {"temp_c": 50.0, "cpu_pct": 90, **extra}) for second in range(60)], 0, 60)
            self.assertEqual(len(rows), 2)
            self.assertEqual({key for key in rows[0] if key.endswith("_mean")}, {f"{key}_mean" for key in extra})

    def test_finds_python_with_onnxruntime(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for name, package in (("a", "numpy"), ("b", "onnxruntime")):
                for file in ("pyvenv.cfg", "bin/python", f"lib/python3.13/site-packages/{package}/__init__.py"):
                    (home / name / file).parent.mkdir(parents=True, exist_ok=True)
                    (home / name / file).write_text("")
            self.assertEqual(bench_cpu.find_python(home), home / "b/bin/python")


if __name__ == "__main__":
    unittest.main()
