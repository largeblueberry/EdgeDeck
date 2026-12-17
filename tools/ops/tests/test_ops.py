"""보드 없이 노트북에서 돈다: python -m unittest discover tools/ops/tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from board_side import good_versions, judge, parse_lines
from explain import explain_reason, explain_speed, explain_state


def entry(action, commit, before=None, ok=True, reason=None, restored=None):
    return {"action": action, "commit": commit, "before": before, "ok": ok, "reason": reason, "restored": restored}


def run(**changes):
    return {"fps": 30, "samples": 1000, "mean_ms": 16.3, "p99_ms": 16.6, "skipped": 0, "silent_seconds": 0.5, "same_boot": True,
            "last_event": "frame", "reason": None, **changes}


def status(**changes):
    return {"current": "a", "running": True, "running_seconds": 60, "result": "success", "run": run(), "history": [entry("deploy", "a")], **changes}


class GoodVersionsTest(unittest.TestCase):
    def test_failed_deploy_is_not_a_version_to_go_back_to(self):
        history = [entry("deploy", "a"), entry("deploy", "b", "a", ok=False, restored="a"), entry("deploy", "c", "a")]
        self.assertEqual(good_versions(history), ["a", "c"])

    def test_rollback_drops_the_version_left_behind(self):
        history = [entry("deploy", "a"), entry("deploy", "b", "a"), entry("deploy", "c", "b"), entry("rollback", "b", "c")]
        self.assertEqual(good_versions(history), ["a", "b"])

    def test_stop_and_start_change_nothing(self):
        history = [entry("deploy", "a"), entry("deploy", "b", "a"), entry("stop", "b", "b"), entry("start", "b", "b")]
        self.assertEqual(good_versions(history), ["a", "b"])


class JudgeTest(unittest.TestCase):
    START, ALIVE = {"event": "start", "release": "a"}, {"event": "alive"}

    def test_waits_until_enough_alive(self):
        self.assertEqual(judge([self.START, self.ALIVE], "a"), (None, None))
        self.assertEqual(judge([self.START, self.ALIVE, self.ALIVE], "a"), (True, None))

    def test_alive_without_start_is_not_enough(self):
        self.assertEqual(judge([self.ALIVE, self.ALIVE], "a"), (None, None))

    def test_error_after_alive_is_failure(self):
        events = [self.START, self.ALIVE, self.ALIVE, {"event": "error", "reason": "고장"}]
        self.assertEqual(judge(events, "a"), (False, "고장"))

    def test_other_version_is_failure(self):
        self.assertFalse(judge([self.START, self.ALIVE, self.ALIVE], "b")[0])

    def test_half_written_line_is_skipped(self):
        self.assertEqual(parse_lines('{"event": "alive"}\n{"eve'), [{"event": "alive"}])


class ExplainTest(unittest.TestCase):
    def level(self, **changes):
        return explain_state(status(**changes))[0]

    def test_running(self):
        self.assertEqual(self.level(), "ok")
        self.assertEqual(self.level(run=run(silent_seconds=10)), "bad")
        self.assertEqual(self.level(run=None), "bad")

    def test_just_started_is_not_a_failure(self):
        self.assertEqual(self.level(run=None, running_seconds=1), "idle")
        self.assertEqual(self.level(run=run(silent_seconds=600, last_event="stop"), running_seconds=1), "idle")

    def test_each_way_of_not_running_has_its_own_title(self):
        titles = [explain_state(status(running=False, **changes))[1] for changes in (
            {"run": run(same_boot=False)},
            {"run": run(last_event="error", reason="CUDA 오류 2")},
            {"run": run(last_event="stop", reason="SIGTERM")},
            {"run": run()},
            {"history": [entry("stop", "a")]},
            {"history": [entry("start", "a", ok=False, reason="x")]},
            {"history": [entry("deploy", "b", "a", ok=False, reason="x", restored="a")]},
            {"current": None, "history": []},
            {"current": None, "history": [entry("deploy", "a", ok=False, reason="x")]},
        )]
        self.assertEqual(len(set(titles)), len(titles), titles)

    def test_unknown_reason_is_not_guessed(self):
        self.assertIn("처음 보는", explain_reason("ZeroDivisionError: division by zero")[0])

    def test_speed(self):
        self.assertIn("17 ms가 남아", explain_speed(run()))
        self.assertIn("모자라", explain_speed(run(p99_ms=40)))
        self.assertIn("재는 중", explain_speed(run(samples=60)))
        self.assertIsNone(explain_speed(None))


if __name__ == "__main__":
    unittest.main()
