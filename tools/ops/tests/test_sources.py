"""Step 1-1/1-2 회귀 시험: targets/ 분리, DeploySource, release_id, flat pack, 옛 robot/ 폴백, format 3."""
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import boards
import ops
import paths
import repo
import session
import sources
import store
from errors import BoardError


class ReleaseIdTest(unittest.TestCase):
    def test_make_and_parse_release_id(self):
        rid = sources.make_release_id("abc1234567", "jetson")
        self.assertEqual(rid, "abc1234567-jetson")
        self.assertEqual(sources.parse_release_id(rid), ("abc1234567", "jetson"))
        self.assertEqual(sources.parse_release_id("abc1234567-pi-sensor"), ("abc1234567", "pi-sensor"))
        self.assertEqual(sources.parse_release_id("abc1234567"), ("abc1234567", None))
        self.assertEqual(sources.parse_release_id(None), (None, None))

    def test_legacy_release_is_treated_as_jetson(self):
        self.assertEqual(sources.effective_source_id(None), "jetson")
        self.assertEqual(sources.effective_source_id("pi"), "pi")

    def test_release_id_validation_rejects_unsafe_names(self):
        for ok in ("abc1234567", "abc1234567-jetson", "abc1234567-pi_1"):
            self.assertTrue(sources.is_release_id(ok), ok)
        for bad in ("", "-abc", "../etc", "abc; rm -rf /", "abc def"):
            self.assertFalse(sources.is_release_id(bad), bad)

    def test_legacy_robot_stub_blocks_old_app_with_update_notice(self):
        """0.7.1 앱이 targets/ 이동 후 버전을 배포하려 할 때 Git 오류 대신 업데이트 안내를 받아야 한다."""
        stub = json.loads((paths.CODE / "robot" / "program.json").read_text(encoding="utf-8"))
        self.assertIsInstance(stub["needs"], list)
        self.assertTrue(repo.version_tuple(stub["min_app"]))
        with self.assertRaises(BoardError) as caught:
            ops.check_app(stub["min_app"], "0.7.1")
        self.assertIn("이상이 필요합니다", str(caught.exception))

    def test_bench_script_points_to_targets_jetson_inference(self):
        text = (paths.CODE / "tools" / "bench" / "bench.ps1").read_text(encoding="utf-8")
        self.assertIn(r"targets\jetson\inference.py", text)
        self.assertNotIn(r"robot\inference.py", text)


class BuiltinTargetRepoTest(unittest.TestCase):
    """임시 Git 저장소에서 targets/jetson, targets/pi, targets/common, 옛 robot/ 폴백을 끝까지 검증한다."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.writer, self.reader = root / "writer", root / "reader"
        self.git(root, "init", "-q", "--bare", "-b", "main", "github")
        self.git(root, "clone", "-q", "github", "writer")
        self.git(self.writer, "switch", "-q", "-c", "main")
        # 1) 옛 robot/ 구조 커밋
        self.write_files(self.writer, {
            "robot/ABOUT.md": "- 옛 Jetson 프로그램 설명",
            "robot/program.json": json.dumps({"needs": ["tensorrt"], "engine": "yolo26n_fp16.engine"}),
            "robot/clock.py": "CLOCK = 1\n",
            "robot/infer_node.py": "from clock import CLOCK\nVALUE = CLOCK\n",
        })
        self.legacy_commit = self.commit("옛 robot 버전", self.writer)
        self.git(self.writer, "push", "-q", "origin", "main")
        self.git(root, "clone", "-q", "github", "reader")

        # 2) targets/common + targets/jetson + targets/pi 로 이동한 커밋
        for old in list((self.writer / "robot").iterdir()):
            old.unlink()
        self.write_files(self.writer, {
            "robot/program.json": json.dumps({"needs": [], "min_app": "0.8.0"}),
            "targets/common/clock.py": "CLOCK = 2\n",
            "targets/common/event_log.py": "LOG = 'ok'\n",
            "targets/jetson/ABOUT.md": "- 새 Jetson 추론 프로그램",
            "targets/jetson/program.json": json.dumps({"needs": ["tensorrt"], "engine": "yolo26n_fp16.engine"}),
            "targets/jetson/infer_node.py": "from clock import CLOCK\nfrom event_log import LOG\nVALUE = (CLOCK, LOG)\n",
            "targets/jetson/robot-infer.service": "[Service]\nWorkingDirectory=%h/robot/current/robot\n",
            "targets/pi/ABOUT.md": "- 파이 생존 신호 프로그램",
            "targets/pi/program.json": json.dumps({"needs": []}),
            "targets/pi/pi_node.py": "from clock import CLOCK\nfrom event_log import LOG\nVALUE = ('pi', CLOCK, LOG)\n",
            "targets/pi/robot-infer.service": "[Service]\nWorkingDirectory=%h/robot/current/robot\n",
        })
        self.moved_commit = self.commit("targets 폴더로 분리", self.writer)
        self.git(self.writer, "push", "-q", "origin", "main")
        self.git(self.reader, "fetch", "-q", "origin", "main")
        self.git(self.reader, "merge", "-q", "--ff-only", "origin/main")

        repo.describe.cache_clear()
        sources.clear_caches()
        self.jetson = sources.BuiltinTarget("jetson", repo_dir=self.reader)
        self.pi = sources.BuiltinTarget("pi", repo_dir=self.reader)

    def git(self, folder, *arguments):
        result = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *arguments],
                                check=True, capture_output=True, text=True)
        return result.stdout.strip()

    def write_files(self, folder, mapping):
        for rel, content in mapping.items():
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def commit(self, subject, folder=None):
        folder = folder or self.writer
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "-m", subject)
        return self.git(folder, "rev-parse", "--short=10", "HEAD")

    def test_release_id_after_deploy_reads_title_same_and_about(self):
        """재검토 1: <커밋>-jetson을 보드가 돌려줘도 제목·same·is_trial·ABOUT.md가 깨지지 않는다."""
        rid = self.jetson.release_id(self.moved_commit)
        self.assertEqual(rid, f"{self.moved_commit}-jetson")
        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "jetson@1.2.3.4"
        fake.call.return_value = {
            "current": rid, "running": True, "running_seconds": 60, "jetson": True,
            "power_mode": "25W", "power_modes": ["25W"], "rollback_to": self.legacy_commit,
            "runs": [{"run": "r1", "release": rid, "fps": 30, "power_mode": "25W", "samples": 1000, "window_seconds": 45,
                      "fps_actual": 30.0, "recent_skipped": 0, "skipped_after_warmup": 0, "mean_ms": 15.0, "p99_ms": 16.0,
                      "temp_c": 45.0, "mem_free_mb": 4000, "gpu_mhz": 306, "silent_seconds": 0.4, "same_boot": True,
                      "boot_ended_cleanly": None, "last_event": "frame", "started_ts": 1000.0, "last_ts": 1060.0, "seconds": 60.0,
                      "reason": None, "system_lines": []}],
            "history": [{"action": "deploy", "commit": rid, "before": self.legacy_commit, "ok": True, "ts": 999.0}],
        }
        service = ops.Ops(fake, self.jetson)
        state = service.read_state()
        self.assertEqual(state["current"]["commit"], self.moved_commit)
        self.assertEqual(state["current"]["subject"], "targets 폴더로 분리")
        self.assertEqual(state["current"]["source"], "jetson")
        self.assertFalse(state["current"]["trial"])
        self.assertTrue(state["changes"]["same"])
        self.assertEqual(state["rollback_to"]["commit"], self.legacy_commit)
        self.assertEqual(state["rollback_to"]["subject"], "옛 robot 버전")
        self.assertEqual(state["rollback_to"]["source"], "jetson")
        self.assertTrue(state["rollback_to"]["legacy"])
        self.assertEqual(self.jetson.read_about(rid), "- 새 Jetson 추론 프로그램")

    def test_different_target_on_same_commit_is_never_same_and_resends(self):
        """재검토 2 + 1차 2: 대상이 jetson -> pi로 바뀌면 같은 커밋이어도 same=False이고 새 파일을 보낸다."""
        jetson_rid = self.jetson.release_id(self.moved_commit)
        pi_rid = self.pi.release_id(self.moved_commit)

        diff = self.pi.changes(jetson_rid, self.moved_commit)
        self.assertFalse(diff["same"])
        self.assertTrue(diff.get("target_changed"))
        self.assertEqual(diff["added"], [], "이 노트북에 없는 커밋으로 오인되지 않도록 None이 아니어야 한다")

        # 접미사 없는 옛 버전도 jetson으로 보므로 pi와 비교하면 다름
        legacy_diff = self.pi.changes(self.legacy_commit, self.moved_commit)
        self.assertFalse(legacy_diff["same"])
        self.assertTrue(legacy_diff.get("target_changed"))

        # 보드에 <commit>-jetson이 이미 있어도 pi 배포 시 <commit>-pi로 새로 전송
        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "pi@1.2.3.5"
        fake.check.return_value = {"jetson": False, "infos": [], "checks": [{"name": "저장 공간", "ok": True, "value": "10GB", "fix": ""}], "versions": []}
        fake.call.side_effect = [
            {"engine": None, "linger": True, "keeps_logs": True, "measuring": False, "good": None, "releases": [jetson_rid], "apps": []},
            {"action": "deploy", "commit": pi_rid, "ok": True},
        ]
        ops.Ops(fake, self.pi).deploy(lambda _: None, {"commit": self.moved_commit})
        fake.send_release.assert_called_once()
        sent_id, sent_tar = fake.send_release.call_args[0]
        self.assertEqual(sent_id, pi_rid)
        with tarfile.open(fileobj=io.BytesIO(sent_tar), mode="r:") as archive:
            names = set(archive.getnames())
            self.assertIn("robot/pi_node.py", names)
            self.assertIn("robot/clock.py", names)
            self.assertNotIn("robot/infer_node.py", names)

    def test_legacy_robot_commit_is_compared_as_jetson_and_about_falls_back(self):
        """재검토 3 + Claude 확인: 접미사 없는 옛 버전은 jetson으로 비교해 첫 배포 변경 목록과 ABOUT.md가 나온다."""
        diff = self.jetson.changes(self.legacy_commit, self.moved_commit)
        self.assertFalse(diff["same"])
        self.assertFalse(diff.get("target_changed", False))
        self.assertTrue(any("targets 폴더로 분리" in line for line in diff["added"]))
        self.assertEqual(self.jetson.read_about(self.legacy_commit), "- 옛 Jetson 프로그램 설명")
        self.assertEqual(self.jetson.read_program(self.legacy_commit)["needs"], ["tensorrt"])

    def test_common_only_change_is_detected_in_changes_waiting_and_trial(self):
        """1차 4: targets/common/만 고쳐도 same=False, waiting, trial 미커밋 차단에 모두 잡힌다."""
        self.write_files(self.writer, {"targets/common/event_log.py": "LOG = 'v2'\n"})
        common_commit = self.commit("common 로그 개선", self.writer)
        self.git(self.writer, "push", "-q", "origin", "main")
        self.git(self.reader, "fetch", "-q", "origin", "main")

        for target in (self.jetson, self.pi):
            diff = target.changes(target.release_id(self.moved_commit), common_commit)
            self.assertFalse(diff["same"], target.id)
            self.assertTrue(any("common 로그 개선" in line for line in diff["added"]), target.id)

        # pi만 수정한 커밋은 jetson에서 same=True 유지
        self.write_files(self.writer, {"targets/pi/pi_node.py": "VALUE = 'pi2'\n"})
        pi_only = self.commit("pi만 수정", self.writer)
        self.git(self.writer, "push", "-q", "origin", "main")
        self.git(self.reader, "fetch", "-q", "origin", "main")
        self.assertTrue(self.jetson.changes(self.jetson.release_id(common_commit), pi_only)["same"])
        self.assertFalse(self.pi.changes(self.pi.release_id(common_commit), pi_only)["same"])

        # dev 브랜치에서 common만 커밋 -> waiting 감지, 미커밋 수정 -> trial 차단
        self.git(self.reader, "merge", "-q", "--ff-only", "origin/main")
        self.git(self.reader, "switch", "-q", "-c", "dev")
        self.write_files(self.reader, {"targets/common/clock.py": "CLOCK = 3\n"})
        self.commit("로컬 common 수정", self.reader)
        self.assertTrue(any("로컬 common 수정" in line for line in self.jetson.latest()["waiting"]))
        self.write_files(self.reader, {"targets/common/clock.py": "CLOCK = 4\n"})
        with self.assertRaises(BoardError):
            self.jetson.trial()

    def test_pack_flattens_common_for_imports_and_rejects_name_collision(self):
        """1차 3: common/이 robot/ 안에 flat하게 풀려 import가 되고, 이름이 겹치면 배포를 막는다."""
        packed = self.jetson.pack(self.moved_commit)
        with tempfile.TemporaryDirectory() as folder:
            with tarfile.open(fileobj=io.BytesIO(packed), mode="r:") as archive:
                archive.extractall(folder)
            robot_dir = Path(folder) / "robot"
            for name in ("infer_node.py", "clock.py", "event_log.py", "robot-infer.service", "program.json"):
                self.assertTrue((robot_dir / name).is_file(), name)
            # 설치본 Python(._pth)은 cwd를 자동 추가하지 않으므로, 보드의 WorkingDirectory(robot/) 하나만 경로에 넣고 import를 확인한다
            result = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.'); import infer_node; print(infer_node.VALUE)"],
                                    cwd=robot_dir, capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.strip(), "(2, 'ok')")

        # 이름 충돌 시 차단
        self.write_files(self.reader, {"targets/jetson/clock.py": "DUP = True\n"})
        dup_commit = self.commit("이름 충돌", self.reader)
        with self.assertRaisesRegex(BoardError, "겹칩니다"):
            self.jetson.pack(dup_commit)

    def test_cached_changes_and_latest_minimize_git_calls_and_do_not_cache_missing(self):
        """리뷰 1: changes()는 두 번째부터 git 0회, latest()는 3회 이하. 없는 커밋은 기억하지 않는다."""
        rid = self.jetson.release_id(self.moved_commit)
        self.assertTrue(self.jetson.changes(rid, self.moved_commit)["same"])
        self.assertIsNotNone(self.jetson.latest())

        real_git = repo.git
        calls = []

        def counted(*args, **kwargs):
            calls.append(args)
            return real_git(*args, **kwargs)

        with patch.object(repo, "git", side_effect=counted):
            self.assertTrue(self.jetson.changes(rid, self.moved_commit)["same"])
            self.assertEqual(len(calls), 0, f"changes() 반복 호출에서 git 호출: {calls}")
            self.assertIsNotNone(self.jetson.latest())
            self.assertLessEqual(len(calls), 3, f"latest() 반복 호출에서 git 호출이 많음: {calls}")

        # 아직 fetch하지 않은 커밋의 실패 결과는 캐시하지 않는다
        self.write_files(self.writer, {"targets/jetson/infer_node.py": "VALUE = 'v2'\n"})
        unfetched = self.commit("아직 받지 않은 커밋", self.writer)
        self.git(self.writer, "push", "-q", "origin", "main")
        before = self.jetson.changes(rid, unfetched)
        self.assertIsNone(before["added"])
        self.assertTrue(self.jetson.fetch())
        after = self.jetson.changes(rid, unfetched)
        self.assertFalse(after["same"])
        self.assertTrue(any("아직 받지 않은 커밋" in line for line in after["added"]))

    def test_changing_source_mid_deploy_does_not_mix_release_id_and_archive(self):
        """리뷰 2 재현: 배포 도중 ops.source가 바뀌어도 시작한 대상(-jetson)의 묶음을 끝까지 보낸다."""
        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "jetson@1.2.3.4"
        service = ops.Ops(fake, self.jetson)

        def switch_during_check():
            service.source = self.pi  # read_board() 도중 대상이 pi로 바뀌는 상황 재현
            return {"jetson": True, "infos": [], "checks": [
                {"name": "저장 공간", "ok": True, "value": "10GB", "fix": ""},
                {"name": "TensorRT (Python)", "ok": True, "value": "10.3.0", "fix": ""},
                {"name": "CUDA 라이브러리", "ok": True, "value": "12.6", "fix": ""},
            ], "versions": [{"name": "TensorRT", "value": "10.3.0"}]}

        fake.check.side_effect = switch_during_check
        jetson_rid = self.jetson.release_id(self.moved_commit)
        fake.call.side_effect = [
            {"engine": {"found": True, "path": "e", "tensorrt": "10.3.0"}, "linger": True, "keeps_logs": True,
             "measuring": False, "good": None, "releases": [], "apps": []},
            {"action": "deploy", "commit": jetson_rid, "ok": True},
        ]
        service.deploy(lambda _: None, {"commit": self.moved_commit})
        sent_id, sent_tar = fake.send_release.call_args[0]
        self.assertEqual(sent_id, jetson_rid)
        with tarfile.open(fileobj=io.BytesIO(sent_tar), mode="r:") as archive:
            names = set(archive.getnames())
            self.assertIn("robot/infer_node.py", names)
            self.assertNotIn("robot/pi_node.py", names)

    def test_missing_target_in_main_allows_board_screen_and_blocks_deploy(self):
        """리뷰 3 재현: main에 targets/pi가 없어도 보드 환경은 열리고, 배포만 막힌다."""
        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "pi@1.2.3.5"
        fake.check.return_value = {"jetson": False, "infos": [], "checks": [
            {"name": "저장 공간", "ok": True, "value": "10GB", "fix": ""},
        ], "versions": [{"name": "Python", "value": "3.11"}]}
        fake.call.return_value = {"engine": None, "linger": True, "keeps_logs": True,
                                  "measuring": False, "good": None, "releases": [], "apps": []}
        service = ops.Ops(fake, self.pi)
        report = service.read_board(self.legacy_commit)
        missing = next(item for item in report["checks"] if item["name"] == "배포할 프로그램")
        self.assertTrue((missing["blocks_deploy"], missing["notice"]))
        self.assertIn("targets/pi", missing["value"])

        with self.assertRaisesRegex(BoardError, "targets/pi"):
            service.deploy(lambda _: None, {"commit": self.legacy_commit})
        fake.send_release.assert_not_called()

    def test_pi_target_reads_legacy_robot_about(self):
        """참고 8: 접미사 없는 옛 실행은 jetson(구 robot/)으로 보고 ABOUT.md를 읽는다."""
        self.assertEqual(self.pi.read_about(self.legacy_commit), "- 옛 Jetson 프로그램 설명")


class BoardSourceStoreSessionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name) / "data"
        for patcher in (patch.dict(os.environ, {paths.DATA_ENV: str(data)}), patch.object(store, "legacy_files", lambda: [])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_store_format_3_saves_source_and_keeps_format_2_compatible(self):
        paths.settings().parent.mkdir(parents=True)
        paths.settings().write_text(json.dumps({"format": 2, "board": "j@1.1.1.1",
                                                "boards": [{"address": "j@1.1.1.1", "label": "Jetson"}]}), encoding="utf-8")
        self.assertEqual(store.get_source("j@1.1.1.1"), {"kind": "builtin", "target": "jetson"})
        store.save_board("p@1.1.1.2", "Pi 4", activate=False)
        store.set_source("p@1.1.1.2", {"kind": "builtin", "target": "pi"})
        store.set_paused("p@1.1.1.2", True)
        store.save_board("p@1.1.1.2", "Pi 4B", activate=False)
        self.assertEqual(store.get_source("p@1.1.1.2"), {"kind": "builtin", "target": "pi"})
        self.assertEqual(store.get_source("j@1.1.1.1"), {"kind": "builtin", "target": "jetson"})

    def test_session_switches_board_source_and_clears_report_cache(self):
        def make_board(address):
            board = MagicMock(spec=boards.Board)
            board.name, board.demo = address, False
            return board

        current = session.Session(make_board=make_board)
        current.add_board("j@1.1.1.1", "Jetson")
        current.add_board("p@1.1.1.2", "Pi 4")
        jetson_ops = current._get_or_create_ops("j@1.1.1.1")
        pi_ops = current._get_or_create_ops("p@1.1.1.2")
        pi_ops._report = {"stale": True}
        current.set_source("p@1.1.1.2", {"kind": "builtin", "target": "pi"})
        self.assertEqual(jetson_ops.source.id, "jetson")
        self.assertEqual(pi_ops.source.id, "pi")
        self.assertIsNone(pi_ops._report)


if __name__ == "__main__":
    unittest.main()
