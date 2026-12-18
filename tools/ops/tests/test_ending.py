"""근거를 고르는 기준을 시험한다: 달라진 때는 남기고, 강조는 한 줄만 하고, 모르는 이유는 지어내지 않는다."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analyze import analyze
from board_side import pick_system_log
from ending import describe_ending
from test_analyze import record

STEADY = {"temp_c": 50, "gpu_mhz": 510, "mem_free_mb": 3000}
OOM = ["robot-infer.service: A process of this unit has been killed by the OOM killer.",
       "robot-infer.service: Main process exited, code=killed, status=9/KILL", "robot-infer.service: Failed with result 'oom-kill'."]


def ending(events, system=(), **run):
    run = {"system_log": [{"mono": events[-1]["mono"] + 0.2, "text": text} for text in system], "same_boot": True, "boot_ended_cleanly": None, **run}
    return describe_ending(run, analyze(events), events)


def keys(result):
    return [line["text"] for line in result["lines"] if line["level"] == "key"]


class EndingTest(unittest.TestCase):
    def test_memory_story_is_told_in_order(self):
        leak = record(board=lambda t: {**STEADY, "mem_free_mb": min(3000, (300 - t) * 60)}, missed=lambda t: 2 if t == 297 else 0)
        result = ending(leak, OOM)
        text = " / ".join(line["text"] for line in result["lines"])
        places = [text.index(words) for words in ("남은 메모리 2.9 GB, 온도", "줄기 시작", "500 MB 아래", "장면 2장", "강제로 껐습니다")]
        self.assertEqual(places, sorted(places), text)
        self.assertEqual(len(keys(result)), 1)
        self.assertIn("메모리가 부족해", keys(result)[0])
        self.assertLessEqual(len(result["lines"]), 12)

    def test_steady_board_has_no_story(self):
        result = ending(record(board=lambda t: STEADY))
        self.assertEqual(keys(result), [])
        self.assertFalse([line for line in result["lines"] if "줄기" in line["text"] or "바뀌었" in line["text"] or "넘었" in line["text"]])
        self.assertIn("끊겼습니다", result["lines"][-1]["text"])

    def test_short_dip_is_not_a_cause(self):
        result = ending(record(board=lambda t: {**STEADY, "mem_free_mb": 400 if 270 <= t < 275 else 3000}))
        self.assertNotIn("500 MB", str(result["lines"]))

    def test_program_error_wins_over_what_followed(self):
        events = record(board=lambda t: STEADY)
        events.append({**events[-1], "event": "error", "mono": events[-1]["mono"] + 0.1, "ts": events[-1]["ts"] + 0.1, "reason": "CUDA 오류 2"})
        self.assertEqual(keys(ending(events, OOM[1:])), ["오류를 남기고 끝났습니다: GPU 작업이 실패했습니다."])

    def test_board_that_lost_power(self):
        self.assertIn("보드의 기록도", keys(ending(record(), same_boot=False, boot_ended_cleanly=False))[0])

    def test_unknown_system_line_is_kept_as_it_is(self):
        self.assertIn("처음 보는 말", [line["text"] for line in ending(record(), ["처음 보는 말"])["lines"]])

    def test_hidden_lines_add_up(self):
        events = record(board=lambda t: STEADY)
        result = ending(events)
        first = result["lines"][0]
        shown = {line["ts"] for line in result["lines"]}
        after = [event for event in events if event["ts"] > first["ts"] + 1e-6 and not any(abs(event["ts"] - ts) < 1e-6 for ts in shown)]
        self.assertEqual(sum(line["hidden"] for line in result["lines"]), len(after))

    def test_points_cover_the_last_minute_only(self):
        result = ending(record(board=lambda t: STEADY))
        self.assertTrue(59 <= len(result["points"]) <= 61)
        self.assertTrue(all(-60 <= point["t"] <= 0 for point in result["points"]))
        self.assertEqual(ending(record(seconds=20))["seconds"], 20)


class SystemLogTest(unittest.TestCase):
    def test_only_lines_about_this_program_with_their_time(self):
        entries = [{"__MONOTONIC_TIMESTAMP": "12500000", "MESSAGE": OOM[0]}, {"__MONOTONIC_TIMESTAMP": "1", "MESSAGE": [1, 2]},
                   {"__MONOTONIC_TIMESTAMP": "1", "MESSAGE": "robot-infer.service: Consumed 3s CPU time."}, {"__MONOTONIC_TIMESTAMP": "1", "MESSAGE": "다른 줄"}]
        self.assertEqual(pick_system_log("\n".join(map(json.dumps, entries))), [{"mono": 12.5, "text": OOM[0]}])


if __name__ == "__main__":
    unittest.main()
