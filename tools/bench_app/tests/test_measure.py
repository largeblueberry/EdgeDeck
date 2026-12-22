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
import summary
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


JETSON = {"measured_at": "2026-12-17T11:04:15+09:00", "model": "yolo26n", "precision": "fp16", "seconds": 60, "target_fps": 30, "cpu_load_cores": 4,
          "board": {"전원 모드": "25W"},
          "measured": {"mean_ms": 16.04, "p99_ms": 16.32, "max_ms": 23.32, "throughput_fps": 30.0, "input": "1x3x640x640", "skipped_frames": 0,
                       "gpu_mhz_mean": 306, "power_w_mean": 7.1, "temp_c_start": 48.0, "temp_c_max": 52.0, "overcurrent_events": None}}


def read(data, *means):
    rows = [measure.fill({"from_s": 30 * index, "mean_ms": mean}) for index, mean in enumerate(means)]
    return {"timeline": rows, **measure.summarize(data)}


class SummaryTextTest(unittest.TestCase):
    def setUp(self):
        busy = {**PI, "measured": {**PI["measured"], "cpu_pct_idle": 18, "slowed_by": ["발열"]}}
        self.results = [read(busy, 105.0), read(JETSON, 16.0, 16.1, 99.0)]  # 마지막 99는 60초 뒤에 남은 짧은 구간

    def test_text(self):
        self.assertEqual(summary.as_text(self.results), """추론 속도 측정 2건

1. Raspberry Pi 4 / yolo26n FP32 320x320
- 조건: 최대 속도, 30초 (2026-12-22 15:00)
- 지연: 평균 105.20 ms, p99 130.00 ms, 최대 150.10 ms
- 처리: 9.5 FPS
- 보드: CPU 1800 MHz, 온도 55 → 71 °C, 속도 제한 발열
- 재기 전: 다른 프로그램이 CPU 18% 사용

2. Jetson / yolo26n FP16 640x640
- 조건: 30 FPS + CPU 4코어, 1분, 25W (2026-12-17 11:04)
- 지연: 평균 16.04 ms, p99 16.32 ms, 최대 23.32 ms
- 처리: 30 FPS, 놓침 0장
- 보드: GPU 306 MHz, 전력 7.1 W, 온도 48 → 52 °C, 속도 제한 안 잼
- 흐름: 처음 30초 16.00 ms → 마지막 30초 16.10 ms
""")

    def test_markdown_has_every_fact_and_even_rows(self):
        lines = summary.as_markdown(self.results).splitlines()[2:]
        self.assertEqual({line.count("|") for line in lines}, {4})
        self.assertIn("| 전력 | - | 7.1 W |", lines)
        self.assertIn("| 속도 제한 | 발열 | 안 잼 |", lines)
        self.assertIn("| 평균 / p99 / 최대 | 105.20 / 130.00 / 150.10 ms | 16.04 / 16.32 / 23.32 ms |", lines)
        names = {name for result in self.results for name, _ in summary.facts(result)} - set(summary.DELAY) | {"평균 / p99 / 최대"}
        self.assertEqual(names, {line.split(" | ")[0][2:] for line in lines[2:]})

    def test_rows_nobody_has_are_left_out(self):
        page = summary.as_markdown([read(PI, 105.0)])
        for name in ("전력", "놓침", "흐름", "재기 전"):
            self.assertNotIn(name, page)
        self.assertIn("| 속도 제한 | 없음 |", page)

    def test_name_with_a_bar_does_not_break_the_table(self):
        self.assertIn("a\\|b FP32", summary.as_markdown([read({**PI, "model": "a|b"})]))

    def test_missing_delay_has_no_unit(self):
        old = {**JETSON, "measured": {**JETSON["measured"], "max_ms": None}}
        self.assertIn("| 평균 / p99 / 최대 | 16.04 ms / 16.32 ms / 안 잼 |", summary.as_markdown([read(old)]))
        self.assertNotIn("안 잼 ms", summary.as_text([read(old)]))

    def test_every_team_result_can_be_copied(self):
        results = measure.load_results()
        self.assertTrue(summary.as_text(results) and summary.as_markdown(results))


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
