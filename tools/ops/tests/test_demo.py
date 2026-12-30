"""예시 화면이 실제 코드와 어긋나지 않는지, 진짜 보드에 접속하지 않는지 본다."""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import demo
import ops
import repo


class DemoTest(unittest.TestCase):
    """예시 보드를 Ops에 넣어 쓴다. 진짜 보드를 쓸 때와 같은 길이다. 전역 함수를 바꿔 끼우지 않는다."""

    def open(self, scene):
        real_run = subprocess.run

        def no_ssh(command, *arguments, **options):
            self.assertNotEqual(command[0], "ssh")
            return real_run(command, *arguments, **options)

        for patcher in (patch.object(demo, "WORK_SECONDS", 0), patch.object(repo, "fetch", lambda **_: True), patch.object(subprocess, "run", no_ssh)):
            patcher.start()
            self.addCleanup(patcher.stop)
        try:
            self.board = demo.DemoBoard(scene)
        except ops.BoardError as error:  # 기록을 일부만 받은 저장소
            self.skipTest(str(error))
        return ops.Ops(self.board)

    def test_running_board(self):
        board = self.open("ok")
        state = board.read_state()
        self.assertEqual((state["level"], state["running"], state["demo"]), ("ok", True, True))
        self.assertEqual([run["ended"]["title"] for run in state["runs"][1:]],
                         ["메모리가 부족해 강제로 꺼졌습니다", "새 버전을 배포하려고 멈췄습니다"])
        self.assertEqual(sorted(item["name"] for item in board.read_board()["changes"]), ["USB 직렬 장치(MCU)", "numpy"])
        for run in state["runs"]:
            self.assertTrue(board.read_run(run["run"])["points"])
            self.assertIn("## 이 실행", board.prepare_question(run["run"])["text"])

    def test_crashed_board(self):
        state = self.open("crash").read_state()
        self.assertEqual((state["running"], state["title"]), (False, "메모리가 부족해 강제로 꺼졌습니다"))

    def test_every_button(self):
        board = self.open("ok")
        old, new = board.read_state()["current"]["commit"], board.source.latest()["commit"]
        self.assertTrue(board.act("deploy", lambda text: None, new)["ok"])
        self.assertEqual(board.read_state()["current"]["commit"], new)
        self.assertEqual(board.read_board()["changes"], [])
        board.act("rollback", lambda text: None)
        self.assertEqual(board.read_state()["current"]["commit"], old)
        board.change_mode("MAXN_SUPER", "아무 값", lambda text: None)
        self.assertEqual(board.read_state()["power_mode"], "MAXN_SUPER")
        board.act("stop", lambda text: None)
        self.assertEqual(board.read_state()["title"], "정상 종료되었습니다")
        board.act("start", lambda text: None)
        self.assertTrue(board.read_state()["running"])

    def test_offline_comes_and_goes(self):
        board = self.open("offline")
        board.read_state()
        self.board.opened -= demo.OFFLINE_EVERY
        with self.assertRaises(ops.Unreachable):
            board.read_state()

    def test_two_boards_do_not_share_what_they_read(self):
        """보드마다 Ops가 따로다. 예전에는 모듈 전역 캐시라 보드를 바꾸면 옛 보드의 실행이 섞일 수 있었다."""
        first = self.open("ok")
        run = first.read_state()["runs"][0]["run"]
        second = ops.Ops(demo.DemoBoard("crash"))
        self.assertIn(run, first._runs)
        self.assertNotIn(run, second._runs)

    def test_delete_older_run_and_protect_latest_run(self):
        """돌고 있는 실행뿐 아니라 멈춘 보드의 가장 최근 실행(메모리 부족 근거)도 지울 수 없다."""
        running = self.open("ok")
        runs = running.read_state()["runs"]
        live_id, older_id = runs[0]["run"], runs[1]["run"]
        self.assertTrue(runs[0]["latest"])
        self.assertFalse(runs[1]["latest"])
        with self.assertRaises(ops.BoardError):
            running.delete_run(live_id)
        self.assertEqual(running.delete_run(older_id), {"ok": True, "deleted": older_id})
        self.assertEqual(len(self.board.deletions), 1)
        remaining = [item["run"] for item in running.read_state()["runs"]]
        self.assertNotIn(older_id, remaining)
        self.assertIn(live_id, remaining)

        crashed = self.open("crash")
        crash_runs = crashed.read_state()["runs"]
        with self.assertRaises(ops.BoardError) as caught:
            crashed.delete_run(crash_runs[0]["run"])
        self.assertIn("가장 최근", str(caught.exception))
        self.assertEqual(crashed.read_state()["title"], "메모리가 부족해 강제로 꺼졌습니다")
        self.assertEqual(crashed.delete_run(crash_runs[1]["run"])["ok"], True)

    def test_demo_overview_has_two_boards_and_switches(self):
        import session
        self.open("ok")  # ssh 차단과 빠른 WORK_SECONDS 설정 재활용
        current = session.Session.for_demo("ok")
        cards = current.overview()
        self.assertEqual([(card["address"], card["level"], card["summary"]) for card in cards],
                         [("demo-ok", "ok", "정상으로 돌고 있습니다"), ("demo-crash", "bad", "메모리가 부족해 강제로 꺼졌습니다")])
        current.use_demo(address="demo-crash")
        self.assertEqual(current.current()[1].read_state()["title"], "메모리가 부족해 강제로 꺼졌습니다")


if __name__ == "__main__":
    unittest.main()
