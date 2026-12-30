"""보드 없이 노트북에서 돈다: python -m unittest discover tools/ops/tests"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import boards
import ops
import board_side
from board_side import good_versions, judge, parse_lines
from explain import explain_health, explain_reason, explain_run, explain_state

A, B = "aaaaaaaaaa", "bbbbbbbbbb"


def entry(action, commit, before=None, ok=True, reason=None, restored=None, ts=1000.0):
    return {"action": action, "commit": commit, "before": before, "ok": ok, "reason": reason, "restored": restored, "ts": ts}


def run(**changes):
    return {"release": A, "fps": 30, "power_mode": "25W", "samples": 1000, "window_seconds": 45, "fps_actual": 30.0,
            "recent_skipped": 0, "skipped_after_warmup": 0, "mean_ms": 16.3, "p99_ms": 16.6, "temp_c": 45.0, "mem_free_mb": 4000, "gpu_mhz": 306, "silent_seconds": 0.5,
            "same_boot": True, "boot_ended_cleanly": None, "last_event": "frame", "last_ts": 1000.0, "reason": None,
            "system_lines": [], **changes}


def status(**changes):
    return {"current": A, "running": True, "running_seconds": 60, "jetson": True, "runs": [run()], "history": [entry("deploy", A, ts=0)], **changes}


class GoodVersionsTest(unittest.TestCase):
    def test_failed_deploy_is_not_a_version_to_go_back_to(self):
        history = [entry("deploy", "a"), entry("deploy", "b", "a", ok=False, restored="a"), entry("deploy", "c", "a")]
        self.assertEqual(good_versions(history), ["a", "c"])

    def test_rollback_drops_the_version_left_behind(self):
        history = [entry("deploy", "a"), entry("deploy", "b", "a"), entry("deploy", "c", "b"), entry("rollback", "b", "c")]
        self.assertEqual(good_versions(history), ["a", "b"])

    def test_mode_change_is_not_a_version(self):
        history = [entry("deploy", "a"), entry("deploy", "b", "a"), entry("mode", None), entry("mode", "b", "b")]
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


# 실제 보드의 시스템 로그에서 본 문장이다
OOM = ["robot-infer.service: A process of this unit has been killed by the OOM killer.",
       "robot-infer.service: Main process exited, code=killed, status=9/KILL"]
KILLED = ["robot-infer.service: Main process exited, code=killed, status=9/KILL", "robot-infer.service: Failed with result 'signal'."]


class WhyItEndedTest(unittest.TestCase):
    def why(self, *history, **changes):
        return explain_run(run(**changes), history)

    def test_every_cause_has_its_own_title(self):
        stopped = {"last_event": "stop", "reason": "SIGTERM"}
        titles = [result["title"] for result in (
            self.why(last_event="error", reason="CUDA 오류 2"),
            self.why(entry("stop", A, A, ts=1001), **stopped),
            self.why(entry("start", A, A, ts=1004), **stopped),
            self.why(entry("deploy", B, A, ts=1005), **stopped),
            self.why(entry("rollback", B, A, ts=1005), **stopped),
            self.why(entry("mode", A, A, ts=1004), **stopped),
            self.why(entry("deploy", A, B, ok=False, reason="정상 신호 없음", ts=1005), **stopped),
            self.why(**stopped),
            self.why(same_boot=False, boot_ended_cleanly=True, **stopped),
            self.why(system_lines=OOM),
            self.why(system_lines=KILLED),
            self.why(system_lines=["robot-infer.service: Main process exited, code=dumped, status=11/SEGV"]),
            self.why(system_lines=["robot-infer.service: State 'stop-sigterm' timed out. Killing.", *KILLED]),
            self.why(same_boot=False, boot_ended_cleanly=False),
            self.why(),
        )]
        self.assertEqual(len(set(titles)), len(titles), titles)

    def test_out_of_memory_is_not_reported_as_a_plain_kill(self):
        self.assertIn("메모리", self.why(system_lines=OOM)["title"])

    def test_stopped_right_after_it_started(self):
        """시작한 동작이 아니라 멈춘 동작을 이유로 말해야 한다."""
        stopped = {"last_event": "stop", "reason": "SIGTERM"}
        ended = run(**stopped)["last_ts"]
        started, stop = entry("mode", A, A, ts=ended - 0.5), entry("stop", A, A, ts=ended + 0.02)
        self.assertEqual(self.why(started, stop, **stopped)["title"], "정상 종료되었습니다")
        self.assertIn("다시 시작", self.why(started, entry("start", A, A, ts=ended + 5), entry("stop", A, A, ts=ended + 20), **stopped)["title"])

    def test_unrecorded_cause_is_said_to_be_unrecorded(self):
        for result in (self.why(), self.why(last_event="stop", reason="SIGTERM")):
            self.assertIn("기록에 없습니다", result["why"])

    def test_power_cut_does_not_suggest_going_back(self):
        """전원이 끊긴 것은 버전과 상관없다. 2026-12-17 플러그를 뽑았을 때의 실제 기록과 같은 모양."""
        result = self.why(same_boot=False, boot_ended_cleanly=False, last_event="alive")
        self.assertEqual(result["level"], "idle")  # 일부러 뽑은 날도 있다
        self.assertNotIn("되돌리", result["todo"])
        self.assertIn("전원 잭", result["todo"])
        self.assertIn("과열이나 메모리 부족은 아니었습니다", result["why"])
        self.assertEqual(len(result["evidence"]), 2)

    def test_power_cut_says_what_was_wrong_before_it(self):
        self.assertIn("온도가 높았", self.why(same_boot=False, boot_ended_cleanly=False, temp_c=95.0)["why"])
        self.assertIn("메모리가 거의", self.why(same_boot=False, boot_ended_cleanly=False, mem_free_mb=200)["why"])

    def test_power_cut_without_numbers_claims_nothing(self):
        result = self.why(same_boot=False, boot_ended_cleanly=False, temp_c=None, mem_free_mb=None)
        self.assertNotIn("아니었습니다", result["why"])
        self.assertEqual(result["evidence"], [])

    def test_old_or_unrelated_action_is_not_blamed(self):
        for other in (entry("stop", A, A, ts=900), entry("stop", A, A, ts=5000), entry("deploy", "c", B, ts=1005)):
            self.assertIn("이 앱이 아닌", self.why(other, last_event="stop", reason="SIGTERM")["title"])


class HealthTest(unittest.TestCase):
    def failed(self, *older, **changes):
        return [check["name"] for check in explain_health(run(**changes), older) if check["ok"] is False]

    def test_each_problem_is_found(self):
        self.assertEqual(self.failed(), [])
        self.assertEqual(self.failed(recent_skipped=3), ["속도"])
        self.assertEqual(self.failed(p99_ms=40), ["여유"])
        self.assertEqual(self.failed(temp_c=95), ["온도"])
        self.assertEqual(self.failed(mem_free_mb=200), ["메모리"])
        self.assertEqual(self.failed(run(release=B, mean_ms=12.0)), ["이전 버전(bbbbbbb)과 비교"])

    def test_earlier_misses_are_mentioned(self):
        """최근 45초만 보면 조금 전에 놓친 것을 모른다."""
        self.assertIn("7장", explain_health(run(skipped_after_warmup=7))[0]["meaning"])
        self.assertNotIn("그 전에는", explain_health(run(skipped_after_warmup=3, recent_skipped=3))[0]["meaning"])

    def test_small_difference_is_not_slower(self):
        self.assertEqual(self.failed(run(release=B, mean_ms=15.5)), [])

    def test_few_samples_are_not_judged(self):
        checks = explain_health(run(samples=60, p99_ms=40), [run(release=B, mean_ms=1.0)])
        self.assertIsNone(checks[0]["ok"])
        self.assertTrue(all(check["ok"] is not False for check in checks))

    def test_older_log_without_board_state(self):
        self.assertEqual(self.failed(temp_c=None, mem_free_mb=None), [])

    def comparison(self, *older, **changes):
        return explain_health(run(**changes), older)[-1]

    def test_disturbed_run_does_not_hide_a_slowdown(self):
        """실제로 있었던 일: 이전 버전의 마지막 실행이 방해를 받아 18.8ms였고, 느려진 새 버전을 빨라졌다고 했다."""
        older = [run(release=B, mean_ms=18.8), run(release=B, mean_ms=11.1)]
        self.assertIs(self.comparison(*older, mean_ms=16.2)["ok"], False)

    def test_different_condition_is_not_compared(self):
        for changes in ({"power_mode": "MAXN_SUPER"}, {"fps": 60}, {"gpu_mhz": 408}, {"gpu_mhz": None}, {"samples": 100}):
            self.assertIsNone(self.comparison(run(release=B, **changes))["ok"], changes)

    def test_compares_with_the_version_right_before(self):
        self.assertIn("ccccccc", self.comparison(run(), run(release="cccccccccc"), run(release=B))["name"])


class StateTest(unittest.TestCase):
    def level(self, **changes):
        return explain_state(status(**changes))["level"]

    def test_running(self):
        self.assertEqual(self.level(), "ok")

    def test_card_and_detail_agree_on_every_state(self):
        """카드(brief)와 상세(status)는 같은 explain_state와 runs를 써서 속도 저하까지 판정이 같다."""
        stopped_clean = run(last_event="stop", reason="SIGTERM")
        cases = (
            ("정상 실행", status()),
            ("실행 중 고장 징후", status(runs=[run(mem_free_mb=300)])),
            ("이전 버전보다 느려짐", status(current=B, runs=[run(release=B, mean_ms=22.0), run(release=A, mean_ms=11.0)])),
            ("첫 배포 실패", status(current=None, running=False, runs=[], history=[entry("deploy", A, ok=False, reason="엔진이 없음")])),
            ("배포 후 시작 실패", status(running=False, runs=[stopped_clean], history=[entry("deploy", A, ok=False, reason="정상 신호 없음")])),
            ("정상 재부팅 후 멈춤", status(running=False, runs=[run(same_boot=False, boot_ended_cleanly=True, last_event="frame")])),
            ("메모리 부족 종료", status(running=False, runs=[run(system_lines=OOM, last_event="frame")])),
            ("사람이 멈춤", status(running=False, runs=[stopped_clean], history=[entry("stop", A, A, ts=1001)])),
        )
        for name, full in cases:
            brief = {**full, "runs": full["runs"], "history": full["history"][-10:]}
            card, detail = explain_state(brief), explain_state(full)
            self.assertEqual((card["level"], card["title"]), (detail["level"], detail["title"]), name)
        self.assertEqual(explain_state(cases[2][1])["level"], "bad")
        self.assertEqual(self.level(runs=[run(recent_skipped=5)]), "bad")
        self.assertEqual(self.level(runs=[run(silent_seconds=10)]), "bad")
        self.assertEqual(self.level(runs=[]), "bad")

    def test_just_started_is_not_a_failure(self):
        self.assertEqual(self.level(runs=[], running_seconds=1), "idle")
        self.assertEqual(self.level(runs=[run(silent_seconds=1, last_event="stop")], running_seconds=1), "idle")

    def test_not_running_tells_why(self):
        titles = [explain_state(status(running=False, **changes))["title"] for changes in (
            {"runs": [run(system_lines=OOM)]},
            {"runs": []},
            {"history": [entry("start", A, ok=False, reason="x")]},
            {"history": [entry("deploy", B, A, ok=False, reason="x", restored=A)]},
            {"current": None, "history": []},
            {"current": None, "history": [entry("deploy", A, ok=False, reason="x")]},
        )]
        self.assertEqual(len(set(titles)), len(titles), titles)

    def test_mode_change_does_not_hide_a_failure(self):
        failed = entry("start", A, ok=False, reason="CUDA 오류 2")
        self.assertEqual(explain_state(status(running=False, history=[failed])),
                         explain_state(status(running=False, history=[failed, entry("mode", None)])))

    def test_unknown_reason_is_not_guessed(self):
        self.assertIn("처음 보는", explain_reason("ZeroDivisionError: division by zero")[0])


class ChangeModeTest(unittest.TestCase):
    """비밀번호가 틀리면 프로그램을 건드리지 않는다."""

    def change(self, mode, error=None):
        board = MagicMock(spec=boards.Board)  # 보드 인터페이스만 흉내 낸다. 무엇을 불렀는지 기록한다
        board.change_power_mode.side_effect = error
        board.call.return_value = entry("mode", A)
        try:
            ops.Ops(board).change_mode(mode, "secret", lambda text: self.assertNotIn("secret", text))
        except ops.BoardError:
            pass
        return board.change_power_mode.called, board.call.called

    def test_restart_only_after_the_mode_changed(self):
        self.assertEqual(self.change("25W"), (True, True))
        self.assertEqual(self.change("25W", ops.BoardError("비밀번호가 맞지 않습니다.")), (True, False))
        self.assertEqual(self.change("2; reboot"), (False, False))


class OtherBoardTest(unittest.TestCase):
    """GPU 클럭과 전원 모드가 없는 라즈베리파이."""
    pi = {"gpu_mhz": None, "power_mode": None}

    def test_previous_version_is_compared_without_gpu_clock(self):
        older = [run(release=B, mean_ms=10.0, **self.pi)]
        for jetson, expected in ((False, False), (True, None)):  # Jetson에서 클럭을 모르면 비교하지 않는다
            self.assertIs(explain_health(run(mean_ms=20.0, **self.pi), older, jetson)[-1]["ok"], expected)

    def test_heat_limit(self):
        for temp, jetson, expected in ((82, True, True), (82, False, False), (60, False, True)):
            check = next(item for item in explain_health(run(temp_c=temp), (), jetson) if item["name"] == "온도")
            self.assertEqual(check["ok"], expected, (temp, jetson))


class PlainProgramTest(unittest.TestCase):
    """센서 수집이나 서버처럼 추론이 아닌 프로그램. README의 조건만 지키면 상태를 볼 수 있어야 한다."""

    def setUp(self):
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.logs, boot = Path(folder.name) / "logs", Path(folder.name) / "boot_id"
        self.logs.mkdir()
        boot.write_text("cd1a5eb9-1111")
        for name, value in (("LOGS", self.logs), ("BOOT_ID", boot), ("read_system_log", lambda _: []), ("is_running", lambda: True),
                            ("service_state", dict), ("read_history", list), ("current_version", lambda: A)):
            patcher = patch.object(board_side, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(board_side.time, "monotonic", lambda: 21.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, start, rest, age=0, common=None):
        import json
        import os
        (self.logs / name).mkdir()
        file = self.logs / name / "sensor.jsonl"
        common = {"run": name, "boot": "cd1a5eb9"} if common is None else common
        lines = [{"event": "start", "release": A, "mono": 0.0, "ts": 1000.0, **start}, *rest]
        file.write_text("".join(json.dumps({**common, **line}) + "\n" for line in lines), encoding="utf-8")
        os.utime(file, (2000 - age, 2000 - age))
        return file

    def alive(self, **fields):
        return [{"event": "alive", "mono": float(t), "ts": 1000.0 + t, **fields} for t in range(1, 21)]

    def state(self):
        return explain_state({**board_side.brief(), "running_seconds": 60})

    def test_start_and_alive_are_enough(self):
        file = self.write("a", {}, self.alive())
        self.assertEqual(judge(parse_lines(file.read_text(encoding="utf-8")), A), (True, None))
        state = self.state()
        self.assertEqual((state["level"], [check["name"] for check in state["health"]]), ("ok", ["신호"]))

    def test_frames_without_target_speed(self):
        self.write("a", {}, [{"event": "frame", "mono": t / 30, "ts": 1000 + t / 30, "latency_ms": 5.0} for t in range(1, 500)] + self.alive(frames=1, skipped=0))
        self.assertEqual(self.state()["level"], "ok")

    def test_inference_that_has_not_started_is_still_measuring(self):
        self.write("a", {"fps": 30}, self.alive(frames=0, skipped=0))
        self.assertIn("재는 중", self.state()["health"][0]["value"])

    def test_broken_old_log_is_left_out(self):
        self.write("old", {}, self.alive(), age=100, common={})
        self.write("new", {}, self.alive())
        runs, unreadable = board_side.read_runs()
        self.assertEqual(([run["run"] for run in runs], unreadable), (["new"], None))

    def test_broken_latest_log_is_not_confused_with_the_run_before(self):
        self.write("old", {}, self.alive(), age=100)
        self.write("new", {}, self.alive(), common={})
        state = self.state()
        self.assertEqual((state["level"], state["title"]), ("bad", "돌고 있지만 기록을 읽을 수 없습니다"))

    def test_stopped_with_a_broken_latest_log_does_not_blame_the_run_before(self):
        self.write("old", {}, [*self.alive(), {"event": "error", "mono": 21.0, "ts": 1021.0, "reason": "예전 오류"}], age=100)
        self.write("new", {}, self.alive(), common={})
        found = {**board_side.brief(), "running": False}
        for history, level in (([], "bad"), ([entry("stop", A, A)], "idle")):
            state = explain_state({**found, "history": history})
            self.assertEqual((state["level"], state["title"]), (level, "멈춰 있고, 마지막 기록을 읽을 수 없습니다"))
            self.assertNotIn("예전 오류", state["detail"])

    def test_run_before_a_broken_log_is_not_shown_as_running(self):
        fake = MagicMock(spec=boards.Board)
        fake.demo = False
        source = MagicMock(spec=ops.DeploySource)
        source.latest.return_value = None
        source.describe.side_effect = lambda commit: {"commit": commit, "subject": ""}
        source.is_trial.return_value = False
        source.describe_config.return_value = {"id": "jetson", "label": "jetson", "paths": []}
        for unreadable, expected in (("KeyError: 'run'", (False, False)), (None, (True, True))):
            fake.call.return_value = {**status(history=[], runs=[run(run="a")]), "unreadable": unreadable, "rollback_to": None, "power_mode": None, "power_modes": []}
            first = ops.Ops(fake, source).read_state()["runs"][0]
            self.assertEqual((first["live"], first["latest"]), expected)


class ActivateTest(unittest.TestCase):
    """버전을 바꾸다 실패하면 누르기 전으로 돌아온다. 배포든 되돌리기든 같다."""

    def activate(self, action, target, running=True, broken=(A,)):
        import tempfile
        now = {"version": B, "running": running}

        def start(commit):
            now.update(version=commit, running=commit not in broken)
            return "켜지지 않음" if commit in broken else None
        with tempfile.TemporaryDirectory() as folder:
            for version in (A, B):
                (Path(folder) / version).mkdir()
            with patch.multiple(board_side, RELEASES=Path(folder), is_measuring=lambda: False, current_version=lambda: now["version"],
                                is_running=lambda: now["running"], start_and_check=start, point_to=lambda commit: now.update(version=commit),
                                systemctl=lambda *_: now.update(running=False), remove_old_releases=lambda: None,
                                record=lambda action, commit, before, **rest: {"action": action, "commit": commit, "before": before, **rest}):
                return board_side.activate(action, target), now

    def test_failure_returns_to_the_running_version(self):
        for action in ("deploy", "rollback"):
            result, now = self.activate(action, A)
            self.assertEqual((result["ok"], result["restored"], now), (False, B, {"version": B, "running": True}), action)
        self.assertIn("원래 버전", ops.summarize(result))

    def test_stopped_program_stays_stopped(self):
        result, now = self.activate("rollback", A, running=False)
        self.assertEqual((result["restored"], now), (B, {"version": B, "running": False}))
        failed = entry("rollback", A, B, ok=False, reason="x", restored=B)
        self.assertIn("되돌리기에 실패", explain_state(status(running=False, current=B, history=[failed]))["title"])

    def test_failed_rollback_does_not_drop_the_restored_version(self):
        history = [entry("deploy", A), entry("deploy", B, A), entry("rollback", A, B, ok=False, restored=B)]
        self.assertEqual(good_versions(history), [A, B])

    def test_program_that_died_after_its_signals_is_not_a_success(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            logs = Path(folder)

            def systemctl(command, *_):
                if command == "start":
                    (logs / "new").mkdir()
                    (logs / "new" / "n.jsonl").write_text("".join(json.dumps(line) + "\n" for line in (
                        {"event": "start", "release": A}, {"event": "alive"}, {"event": "alive"})), encoding="utf-8")
                return MagicMock(returncode=0)
            for running, expected in (([False], "기록 없이 끝남"), ([True, False], "기록 없이 끝남"), ([True, True], None)):
                with patch.multiple(board_side, LOGS=logs, systemctl=systemctl, point_to=lambda _: None, is_running=MagicMock(side_effect=running), last_words=lambda: "기록 없이 끝남"):
                    self.assertEqual(board_side.start_and_check(A), expected)
                for file in (logs / "new").iterdir():
                    file.unlink()
                (logs / "new").rmdir()


class ActTest(unittest.TestCase):
    def test_only_what_the_person_saw_is_deployed(self):
        target = {"commit": B, "subject": "방금 합친 것"}
        source = MagicMock(spec=ops.DeploySource)
        source.id, source.label = "jetson", "jetson"
        source.fetch.return_value = True
        source.latest.return_value = target
        board = ops.Ops(MagicMock(spec=boards.Board), source)
        with patch.object(board, "deploy") as deploy:
            with self.assertRaisesRegex(ops.BoardError, "방금 합친 것"):
                board.act("deploy", lambda text: None, A, "jetson")
            deploy.assert_not_called()
            with self.assertRaisesRegex(ops.BoardError, "배포 대상이 바뀌어"):
                board.act("deploy", lambda text: None, B, "pi")
            deploy.assert_not_called()
            board.act("deploy", lambda text: None, B, "jetson")
            deploy.assert_called_once()
            self.assertEqual(source.fetch.call_count, 2)

    def test_refused_is_not_unreachable(self):
        for error, unreachable in (("a@b: Permission denied (publickey).", False), ("Host key verification failed.", False),
                                   ("connect to host b port 22: Permission denied", True), ("Connection timed out", True)):
            result = type("Result", (), {"returncode": 255, "stderr": error.encode()})
            with patch.object(boards.subprocess, "run", return_value=result), self.assertRaises(ops.BoardError) as raised:
                boards.SshBoard("a@b").ssh("true", None, 1)
            self.assertIs(isinstance(raised.exception, ops.Unreachable), unreachable, error)



class TerminalTest(unittest.TestCase):
    def test_terminal_can_ask_questions(self):
        """사람이 쓰는 창이다. BatchMode가 있으면 처음 보는 보드에서 yes를 물을 수 없다."""
        for use_wt in (True, False):
            command = boards.terminal_command("me@192.168.0.10", use_wt)
            self.assertEqual(command[-2:], ["ssh", "me@192.168.0.10"])
            self.assertNotIn("BatchMode=yes", command)


class AppVersionTest(unittest.TestCase):
    def test_code_that_needs_a_newer_app_is_not_deployed(self):
        ops.check_app(None, "0.1.0")  # 적지 않았으면 통과
        ops.check_app("0.1.0", "0.1.0")
        ops.check_app("0.1.2", "0.1.10")  # 글자로 비교하면 여기서 막힌다
        for mine in ("0.1.0", "모름"):
            with self.assertRaises(ops.BoardError, msg=mine) as caught:
                ops.check_app("0.2.0", mine)
            self.assertIn("0.2.0 이상", str(caught.exception))

    def test_newest_app_is_kept_after_an_older_deploy(self):
        """누군가 오래된 앱으로 배포해도, 더 새 앱으로 배포한 적이 있다는 알림이 사라지지 않는다."""
        def deployed(number, commit, ok=True):
            return {**entry("deploy", A, ok=ok), "app": {"number": number, "commit": commit}}
        history = [deployed("0.1.2", "c2" * 20), deployed("0.1.5", "c5" * 20, ok=False), *[entry("stop", A)] * 30, deployed("0.1.0", "c0" * 20)]
        apps = board_side.deployed_apps(history)
        self.assertEqual([app["number"] for app in apps], ["0.1.2", "0.1.0"], "실패한 배포는 빼고, 20줄 넘게 지나도 남는다")
        with patch.object(ops, "is_newer_app", lambda app, mine: app["number"] != "0.1.0"):
            self.assertEqual(ops.newer_app(apps, {}), {"number": "0.1.2", "commit": "c2c2c2c"})
            self.assertIsNone(ops.newer_app([deployed("0.1.0", "c0")["app"]], {}))

    def test_same_number_picks_the_latest_and_asks_git_once_per_commit(self):
        asked = []
        apps = [{"number": "0.1.0", "commit": "old"}, {"number": "0.1.0", "commit": "new"}, {"number": "0.1.0", "commit": "new"}]
        with patch.object(ops, "is_newer_app", lambda app, mine: asked.append(app["commit"]) or True):
            self.assertEqual(ops.newer_app(apps, {})["commit"], "new")
        self.assertEqual(asked, ["old", "new"])

    def test_same_number_shows_the_commit(self):
        mine = {"number": "0.1.0", "commit": "aaaaaaa"}
        self.assertEqual(ops.app_label({"number": "0.1.0", "commit": "bbbbbbbbbb"}, mine), "0.1.0 (bbbbbbb)")
        self.assertEqual(ops.app_label({"number": "0.1.2", "commit": "bbbbbbb"}, mine), "0.1.2")


class DeleteRunTest(unittest.TestCase):
    def test_finished_run_folder_is_deleted_and_latest_run_is_protected(self):
        """가장 최근 실행(돌고 있거나 멈춤 상태의 근거)은 막고, 그 이전 실행은 지우고 감사 기록을 남긴다."""
        import json
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            logs, deletions, boot_id = root / "logs", root / "deletions.jsonl", root / "boot_id"
            boot_id.write_text("cd1a5eb9-0000-0000-0000-000000000000\n", encoding="utf-8")
            old_dir, latest_dir = logs / "20261218-100000-aaaa", logs / "20261218-110000-bbbb"
            old_dir.mkdir(parents=True)
            latest_dir.mkdir(parents=True)
            (old_dir / "infer.jsonl").write_text(
                json.dumps({"event": "start", "release": A, "invocation": "inv-old"}) + "\n"
                + json.dumps({"event": "stop", "reason": "SIGTERM"}) + "\n",
                encoding="utf-8",
            )
            (old_dir / "facts.json").write_text("{}", encoding="utf-8")
            latest_log = latest_dir / "infer.jsonl"
            latest_log.write_text(json.dumps({"event": "start", "release": B, "invocation": "inv-live"}) + "\n", encoding="utf-8")
            os.utime(old_dir / "infer.jsonl", (1000, 1000))
            os.utime(latest_log, (2000, 2000))
            with patch.object(board_side, "LOGS", logs), \
                    patch.object(board_side, "DELETIONS", deletions), \
                    patch.object(board_side, "BOOT_ID", boot_id), \
                    patch.object(board_side, "service_state", lambda: {"InvocationID": "inv-live"}), \
                    patch.dict(os.environ, {"SSH_CONNECTION": "192.168.0.23 51234 192.168.0.50 22"}):
                with patch.object(board_side, "is_running", lambda: True):
                    for bad in ("../logs", "a/b", "", "20261218-999999-cccc"):
                        with self.assertRaises(RuntimeError, msg=bad):
                            board_side.delete_run(bad)
                    with self.assertRaises(RuntimeError) as caught:
                        board_side.delete_run(latest_dir.name, "테스터")
                    self.assertIn("돌고 있는", str(caught.exception))
                with patch.object(board_side, "is_running", lambda: False):
                    with self.assertRaises(RuntimeError) as caught:
                        board_side.delete_run(latest_dir.name, "테스터")
                    self.assertIn("가장 최근", str(caught.exception))
                    self.assertTrue(latest_dir.exists())

                    result = board_side.delete_run(old_dir.name, "LAPTOP-HW01")
                    self.assertEqual(result, {"ok": True, "deleted": old_dir.name, "audit_saved": True})
                    self.assertFalse(old_dir.exists())
                    self.assertTrue(latest_dir.exists())

            audit = [json.loads(line) for line in deletions.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(audit), 1)
            self.assertEqual((audit[0]["run"], audit[0]["release"], audit[0]["last_event"], audit[0]["reason"]),
                             (old_dir.name, A, "stop", "SIGTERM"))
            self.assertEqual((audit[0]["who"], audit[0]["ip"], audit[0]["boot"]), ("LAPTOP-HW01", "192.168.0.23", "cd1a5eb9"))

    def test_ops_delete_run_clears_caches_and_rejects_bad_id(self):
        fake = MagicMock(spec=boards.Board)
        fake.call.return_value = {"ok": True, "deleted": "20261218-100000-aaaa"}
        service = ops.Ops(fake)
        service._runs["20261218-100000-aaaa"] = {"run": "20261218-100000-aaaa"}
        service._analyzed["20261218-100000-aaaa"] = {"title": "정상"}
        with self.assertRaises(ops.BoardError):
            service.delete_run("../secret")
        fake.call.assert_not_called()
        with patch.object(ops, "who_am_i", lambda: "테스터"):
            result = service.delete_run("20261218-100000-aaaa")
        self.assertTrue(result["ok"])
        fake.call.assert_called_once_with("delete-run", "20261218-100000-aaaa", "테스터", timeout=30)
        self.assertNotIn("20261218-100000-aaaa", service._runs)
        self.assertNotIn("20261218-100000-aaaa", service._analyzed)


if __name__ == "__main__":
    unittest.main()
