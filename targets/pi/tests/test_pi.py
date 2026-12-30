"""보드 없이 노트북에서 돈다: python -m unittest discover targets/pi/tests"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

PI = Path(__file__).resolve().parent.parent
OPS = PI.parent.parent / "tools" / "ops"
sys.path[:0] = [str(PI), str(PI.parent / "common"), str(OPS)]

import board_side
from clock import FakeClock
from event_log import EventLog, create_run
from explain import explain_state
from pi_node import run


class PiNodeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.logs = Path(temporary.name)
        self.clock = FakeClock(mono=100.0, wall=1_700_000_000.0)

    def open_log(self):
        folder = create_run(self.logs, self.clock, "abcd1234")
        log = EventLog(folder, "pi", self.clock, host="pi4", boot="abcd1234")
        self.addCleanup(log.close)
        self.log = log
        return log, folder / "pi.jsonl"

    def read(self, path):
        self.log.flush()
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_start_alive_stop_passes_deploy_judge_and_status(self):
        """pi_node가 남기는 기록만으로 배포 판정(judge)과 상태 화면(explain_state)이 정상으로 나온다."""
        log, path = self.open_log()
        release = "abc1234567-pi"
        log.write("start", release=release, time_synced=True)
        end = self.clock.mono() + 3.5
        reason = run(log, self.clock, lambda: "SIGTERM" if self.clock.mono() >= end else None,
                     lambda: {"temp_c": 52.0, "mem_free_mb": 2800})
        self.assertEqual(reason, "SIGTERM")

        records = self.read(path)
        self.assertEqual([r["seq"] for r in records], list(range(len(records))))
        alive = [r for r in records if r["event"] == "alive"]
        self.assertGreaterEqual(len(alive), 3)
        self.assertEqual({(r["temp_c"], r["mem_free_mb"]) for r in alive}, {(52.0, 2800)})
        self.assertEqual(board_side.judge(records, release), (True, None))

        # collect_facts -> explain_state 까지 끝까지 호환 확인 (fps 없음 -> '신호 정상' + 온도 + 메모리)
        facts = board_side.collect_facts(path, "abcd1234")
        facts.update(same_boot=True, silent_seconds=0.3, system_log=[], system_lines=[])
        state = explain_state({
            "current": release, "running": True, "running_seconds": 30, "jetson": False,
            "runs": [facts], "history": [{"action": "deploy", "commit": release, "before": None, "ok": True, "ts": 1000.0}],
        })
        self.assertEqual(state["level"], "ok")
        self.assertEqual([check["name"] for check in state["health"]], ["신호", "온도", "메모리"])

        log.write("stop", reason=reason)
        self.assertEqual(self.read(path)[-1]["event"], "stop")

    def test_program_json_requires_no_tensorrt(self):
        program = json.loads((PI / "program.json").read_text(encoding="utf-8"))
        self.assertEqual(program["needs"], [])


if __name__ == "__main__":
    unittest.main()
