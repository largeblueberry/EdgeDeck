"""AI에게 넘기는 글에 넣지 말아야 할 것이 들어가지 않고, 없는 값을 있는 것처럼 쓰지 않는지 본다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analyze import analyze
from handoff import build, suggest_question
from test_analyze import record

BOARD = {"board": "my-board", "versions": [{"name": "TensorRT", "value": "10.3.0"}, {"name": "ROS 2", "value": None}]}
ENDED = {"level": "bad", "title": "오류로 멈췄습니다", "why": "", "evidence": ["엔진이 없음: /home/someone/robot/a.engine"]}


def run(**changes):
    return {"run": "test", "release": "a" * 10, "about": {"commit": "a" * 10, "subject": "제목"}, "started_ts": 5000.0, "last_ts": 5300.0,
            "live": False, "ended": ENDED, "seconds": 300, "power_mode": "25W", "mean_ms": 16.5, "p99_ms": 17, "skipped_after_warmup": 2, **changes}


class HandoffTest(unittest.TestCase):
    def text(self, report=None, program=None, **changes):
        one = run(**changes)
        return build(one, report, [one], [], BOARD, None, program)

    def test_account_and_board_name_are_not_sent(self):
        text = self.text()
        self.assertNotIn("someone", text)
        self.assertNotIn("my-board", text)
        self.assertIn("~/robot/a.engine", text)

    def test_missing_values_are_named_not_shown_as_columns(self):
        without, steady = self.text(analyze(record())), {"temp_c": 45, "gpu_mhz": 306, "mem_free_mb": 4000}
        self.assertNotIn("온도 °C", without)
        self.assertIn("- 온도\n", without.split("## 기록에 없는 것")[1])
        self.assertIn("온도 °C", self.text(analyze(record(board=lambda t: steady))))
        self.assertIn("ROS 2: 설치되지 않음", without)

    def test_run_that_ended_before_inference(self):
        self.assertIn("오류로 멈췄습니다", self.text(None))

    def test_program_is_described_by_its_own_version(self):
        self.assertIn("- 지도를 만드는 프로그램", self.text(program="- 지도를 만드는 프로그램"))
        self.assertIn("이 버전에는 프로그램 설명이 없습니다", self.text())

    def test_question_fits_what_happened(self):
        missed = analyze(record(missed=lambda t: 2 if t == 100 else 0))
        questions = {suggest_question(run(), None), suggest_question(run(live=True), missed), suggest_question(run(live=True), analyze(record()))}
        self.assertEqual(len(questions), 3)

    def test_plain_pi_run_omits_inference_terms_and_none_columns(self):
        """fps가 없는 파이 실행의 AI 질문에는 추론용 용어('놓친 장면', 'p99')와 None 칸이 섞이지 않는다."""
        first = run(run="pi-1", release="cd024a8000-pi", fps=None, power_mode=None, mean_ms=None, p99_ms=None,
                    skipped_after_warmup=0, temp_c=40.4, mem_free_mb=3521, live=True)
        older = run(run="pi-0", release="cd024a8000-pi", fps=None, power_mode=None, mean_ms=None, p99_ms=None,
                    skipped_after_warmup=0, live=False, ended={"level": "idle", "title": "정상 종료되었습니다", "why": "", "evidence": []})
        text = build(first, None, [first, older], [], BOARD, None, "- 라즈베리파이 기본 프로그램")
        for unwanted in ("놓친 장면", "p99", "평균 ms", "전원 모드", "None"):
            self.assertNotIn(unwanted, text)
        self.assertIn("## 같은 보드의 다른 실행", text)
        self.assertIn("40 °C", text)
        self.assertIn("3.4 GB", text)


if __name__ == "__main__":
    unittest.main()
