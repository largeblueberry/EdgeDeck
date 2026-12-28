"""만든 기록으로 시험한다: 넣은 이상은 찾고, 넣지 않은 이상은 만들어 내지 않는다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analyze import analyze


def record(seconds=300, latency=lambda t: 16.5, missed=lambda t: 0, stage="after", board=lambda t: {}):
    """30 FPS로 돈 기록. latency(t)는 추론 시간, missed(t)는 그 1초에 놓친 장면 수, stage는 어디서 시간을 썼는지."""
    common, period = {"run": "test"}, 1 / 30
    events = [{**common, "event": "start", "mono": 1000.0, "ts": 5000.0, "fps": 30, "engine": "e", "release": "a", "power_mode": "25W"}]
    skipped = turn = 0
    for second in range(seconds):
        skip = missed(second)
        while turn < (second + 1) * 30:
            t, late, spent = turn * period, 0, latency(turn * period)
            if skip and turn % 30 == 10:  # 이 장 때문에 다음 차례들을 놓친다
                if stage == "inference":
                    spent = 40 + (skip - 1) * period * 1000
                elif stage == "start":
                    late = 0.025
                turn += skip
                skipped += skip
            end = t + late + spent / 1000
            events.append({**common, "event": "frame", "mono": 1000 + end, "ts": 5000 + end, "latency_ms": spent})
            turn += 1
        t = second + 1
        events.append({**common, "event": "alive", "mono": 1000.0 + t, "ts": 5000.0 + t, "frames": 0, "skipped": skipped, **board(second)})
    return events


class AnalyzeTest(unittest.TestCase):
    def test_program_without_target_speed_has_no_speed_report(self):
        events = record(seconds=20)
        del events[0]["fps"]
        self.assertIsNone(analyze(events))

    def titles(self, **changes):
        return [moment["title"] for moment in analyze(record(**changes))["moments"]]

    def test_quiet_run_has_nothing_to_report(self):
        report = analyze(record(latency=lambda t: 16.5 + (t * 7 % 1) * 0.5))
        self.assertEqual((report["level"], report["moments"]), ("ok", []))

    def test_start_up_misses_are_not_an_incident(self):
        report = analyze(record(missed=lambda t: 3 if t == 0 else 0))
        self.assertEqual((report["level"], report["moments"]), ("ok", []))
        self.assertIn("켠 직후 3장", dict(report["facts"])["놓친 장면"])

    def test_close_misses_are_one_incident_and_far_ones_are_two(self):
        self.assertEqual(self.titles(missed=lambda t: 2 if t in (100, 130) else 0), ["4장을 놓쳤습니다"])
        self.assertEqual(self.titles(missed=lambda t: 2 if t in (50, 250) else 0), ["2장을 놓쳤습니다"] * 2)

    def test_each_stage_is_told_apart(self):
        for stage, text in (("inference", "다 쓰거나 넘겨서"), ("start", "늦게 시작해서"), ("after", "멈춰 있어서")):
            report = analyze(record(missed=lambda t: 2 if t == 100 else 0, stage=stage))
            self.assertEqual([(miss["stage"], miss["count"]) for miss in report["misses"]], [(stage, 2)])
            self.assertIn(text, report["moments"][0]["detail"])

    def test_inference_just_under_the_limit_is_not_called_a_stall(self):
        """실제로 있었던 일: 33.2 ms 걸려 다음 차례를 놓쳤는데, 제한 시간 안에 끝났다고만 설명했다."""
        events = record()
        frames = [event for event in events if event["event"] == "frame"]
        slow = frames[3000]
        slow["mono"] += (33.2 - slow["latency_ms"]) / 1000
        slow["latency_ms"] = 33.2
        events.remove(frames[3001])
        self.assertEqual([miss["stage"] for miss in analyze(events)["misses"]], ["inference"])

    def test_lasting_change_is_found_with_the_clock(self):
        report = analyze(record(latency=lambda t: 16.5 if t < 150 else 11, board=lambda t: {"gpu_mhz": 306 if t < 150 else 510}))
        self.assertEqual([moment["title"] for moment in report["moments"]], ["추론이 빨라졌습니다: 16.5 → 11.0 ms"])
        self.assertIn("306 → 510", report["moments"][0]["why"])

    def test_short_change_is_not_a_level(self):
        self.assertEqual(self.titles(latency=lambda t: 11 if 100 <= t < 110 else 16.5), [])

    def test_unknown_cause_is_not_guessed(self):
        miss = {"missed": lambda t: 1 if t == 100 else 0}
        self.assertIn("온도", analyze(record(**miss))["missing"])
        steady = {"temp_c": 45, "gpu_mhz": 306, "mem_free_mb": 4000}
        report = analyze(record(board=lambda t: steady, **miss))
        self.assertIn("변하지 않았습니다", report["moments"][0]["why"])
        self.assertNotIn("온도", report["missing"])

    def test_cannot_keep_up(self):
        self.assertIn("내내", analyze(record(latency=lambda t: 16, missed=lambda t: 10))["title"])

    def test_short_or_empty_run(self):
        self.assertIn("짧습니다", analyze(record(seconds=5))["title"])
        self.assertIsNone(analyze([{"event": "error", "mono": 1, "ts": 1}]))

    def test_long_run_stays_small(self):
        self.assertLessEqual(len(analyze(record(seconds=3700))["points"]), 120)


if __name__ == "__main__":
    unittest.main()
