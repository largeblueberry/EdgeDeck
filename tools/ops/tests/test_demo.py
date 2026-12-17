"""예시 화면이 실제 코드와 어긋나지 않는지, 진짜 보드에 접속하지 않는지 본다."""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import demo
import ops


class DemoTest(unittest.TestCase):
    def open(self, scene):
        real_run = subprocess.run

        def no_ssh(command, *arguments, **options):
            self.assertNotEqual(command[0], "ssh")
            return real_run(command, *arguments, **options)

        for patcher in (patch.object(demo, "WORK_SECONDS", 0), patch.object(ops, "fetch", lambda: True), patch.object(ops, "_reports", {}), patch.object(ops, "_runs", {}),
                        patch.object(ops, "_board", None), patch.object(subprocess, "run", no_ssh)):
            patcher.start()
            self.addCleanup(patcher.stop)
        try:
            board = demo.DemoBoard(scene)
        except ops.BoardError as error:  # 기록을 일부만 받은 저장소
            self.skipTest(str(error))
        patcher = patch.multiple(ops, **board.replacements())
        patcher.start()
        self.addCleanup(patcher.stop)
        return board

    def test_running_board(self):
        self.open("ok")
        state = ops.read_state("demo")
        self.assertEqual((state["level"], state["running"]), ("ok", True))
        self.assertEqual([run["ended"]["title"] for run in state["runs"][1:]],
                         ["메모리가 부족해 강제로 꺼졌습니다", "새 버전을 배포하려고 멈췄습니다"])
        self.assertEqual(sorted(item["name"] for item in ops.read_board("demo")["changes"]), ["USB 직렬 장치(MCU)", "numpy"])
        for run in state["runs"]:
            self.assertTrue(ops.read_run("demo", run["run"])["points"])
            self.assertIn("## 이 실행", ops.prepare_question("demo", run["run"])["text"])

    def test_crashed_board(self):
        self.open("crash")
        state = ops.read_state("demo")
        self.assertEqual((state["running"], state["title"]), (False, "메모리가 부족해 강제로 꺼졌습니다"))

    def test_every_button(self):
        self.open("ok")
        old, new = ops.read_state("demo")["current"]["commit"], ops.latest()["commit"]
        self.assertTrue(ops.act("demo", "deploy", lambda text: None, new)["ok"])
        self.assertEqual(ops.read_state("demo")["current"]["commit"], new)
        self.assertEqual(ops.read_board("demo")["changes"], [])
        ops.act("demo", "rollback", lambda text: None)
        self.assertEqual(ops.read_state("demo")["current"]["commit"], old)
        ops.change_mode("demo", "MAXN_SUPER", "아무 값", lambda text: None)
        self.assertEqual(ops.read_state("demo")["power_mode"], "MAXN_SUPER")
        ops.act("demo", "stop", lambda text: None)
        self.assertEqual(ops.read_state("demo")["title"], "사람이 멈췄습니다")
        ops.act("demo", "start", lambda text: None)
        self.assertTrue(ops.read_state("demo")["running"])

    def test_offline_comes_and_goes(self):
        board = self.open("offline")
        ops.read_state("demo")
        board.opened -= demo.OFFLINE_EVERY
        with self.assertRaises(ops.Unreachable):
            ops.read_state("demo")


if __name__ == "__main__":
    unittest.main()
