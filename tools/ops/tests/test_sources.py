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


class ExternalGitValidationTest(unittest.TestCase):
    def test_valid_and_invalid_urls_branches_and_subdirs(self):
        for good in (
            "https://github.com/team/project.git",
            "https://github.com/team/project",
            "ssh://git@github.com/team/project.git",
            "git@github.com:team/project.git",
        ):
            self.assertEqual(sources.validate_git_url(good), good)

        for bad in (
            "",
            "-oProxyCommand=calc",
            "https://user:token@github.com/team/project.git",
            "https://ghp_secret@github.com/team/project.git",
            "http://github.com/team/project.git",
            "file:///tmp/repo",
            r"C:\Users\team\repo",
            "https://github.com/team/project?token=1",
            "ssh://user:pass@github.com/team/project.git",
            "git@-evil:team/project.git",
            "git@github.com:../secret.git",
            "https://github.com/team/repo with space",
        ):
            with self.assertRaises(BoardError, msg=bad):
                sources.validate_git_url(bad)

        # 설정 파일이나 API로는 _allow_local을 켤 수 없다
        with self.assertRaises(BoardError):
            sources.normalize_source_config({"kind": "git", "url": r"C:\local\repo", "_allow_local": True})

        self.assertEqual(sources.validate_git_branch(None), "main")
        self.assertEqual(sources.validate_git_branch(""), "main")
        self.assertEqual(sources.validate_git_branch("release/v1.0"), "release/v1.0")
        for bad_branch in ("-main", "a..b", "a b", "main.lock", "@{1}", "/main", "main/", "a~1"):
            with self.assertRaises(BoardError, msg=bad_branch):
                sources.validate_git_branch(bad_branch)

        self.assertEqual(sources.validate_git_subdir(None), "")
        self.assertEqual(sources.validate_git_subdir(""), "")
        self.assertEqual(sources.validate_git_subdir("."), "")
        self.assertEqual(sources.validate_git_subdir("targets/pi/"), "targets/pi")
        for bad_dir in ("-pi", "../pi", "/etc", r"targets\pi", "C:/pi", "a//b", "a/../b"):
            with self.assertRaises(BoardError, msg=bad_dir):
                sources.validate_git_subdir(bad_dir)

    def test_source_id_ignores_branch_and_normalizes_dot_git(self):
        a = sources.external_source_id("https://github.com/Team/Project.git", "pi")
        b = sources.external_source_id("https://GITHUB.COM/Team/Project/", "pi")
        c = sources.external_source_id("https://github.com/Team/Project.git", "jetson")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertTrue(a.startswith("git_") and len(a) == 10)
        self.assertTrue(sources.is_release_id(sources.make_release_id("abc1234567", a)))
        self.assertEqual(sources.parse_release_id(sources.make_release_id("abc1234567", a)), ("abc1234567", a))


class GitErrorClassificationAndSshTest(unittest.TestCase):
    def test_ssh_connection_error_beats_access_rights_message(self):
        """재검토 1: SSH 연결이 끊겼을 때 함께 나오는 'correct access rights' 때문에 권한 오류로 오판하면 안 된다."""
        ssh_closed = repo.GitCommandError(
            "Git 오류",
            stderr=("ssh: connect to host 127.0.0.1 port 1: Connection refused\n"
                    "fatal: Could not read from remote repository.\n"
                    "Please make sure you have the correct access rights and the repository exists."),
        )
        msg = sources.classify_git_error(ssh_closed, "ssh://127.0.0.1:1/repo.git", "main")
        self.assertIn("연결하지 못했습니다", msg)
        self.assertNotIn("권한", msg)

        host_key = repo.GitCommandError("Git 오류", stderr="Host key verification failed.\nfatal: Could not read from remote repository.")
        self.assertIn("호스트 키", sources.classify_git_error(host_key, "git@example.com:a/b.git", "main"))

        timeout_err = repo.GitCommandError("시간 초과", timed_out=True)
        self.assertIn("응답하지 않습니다", sources.classify_git_error(timeout_err, "https://example.com/a/b.git", "main"))

        no_branch = repo.GitCommandError("Git 오류", stderr="fatal: couldn't find remote ref missing-branch")
        self.assertIn("missing-branch", sources.classify_git_error(no_branch, "https://example.com/a/b.git", "missing-branch"))

        auth_err = repo.GitCommandError("Git 오류", stderr="fatal: unable to access 'https://github.com/a/b.git/': The requested URL returned error: 403")
        auth_msg = sources.classify_git_error(auth_err, "https://github.com/a/b.git", "main")
        self.assertIn("권한", auth_msg)
        self.assertIn("PuTTY", auth_msg)

    def test_ssh_command_preserves_user_config_and_per_repo_locks_are_independent(self):
        """재검토 2 + 설계 5: core.sshCommand / GIT_SSH_COMMAND를 덮어쓰지 않고 옵션만 보탠다."""
        self.assertEqual(repo.build_ssh_command(env_command="", core_command=""), "ssh -o BatchMode=yes -o ConnectTimeout=10")
        self.assertEqual(
            repo.build_ssh_command(env_command="", core_command="C:/Windows/System32/OpenSSH/ssh.exe"),
            "C:/Windows/System32/OpenSSH/ssh.exe -o BatchMode=yes -o ConnectTimeout=10",
        )
        self.assertEqual(
            repo.build_ssh_command(env_command="my-ssh -o BatchMode=yes", core_command="ignored"),
            "my-ssh -o BatchMode=yes -o ConnectTimeout=10",
        )
        self.assertIsNot(repo.repo_lock(Path("a")), repo.repo_lock(Path("b")))
        self.assertIs(repo.repo_lock(Path("a")), repo.repo_lock(Path("a")))


class ExternalGitSourceRepoTest(unittest.TestCase):
    """임시 bare 원격 저장소로 외부 Git 받기, 새 커밋 감지, 비교, 루트/하위 폴더 묶기, 옛 버전 출처 표시를 검증한다."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.data = root / "data"
        self.remote = root / "team-project.git"
        self.work = root / "work"
        patcher = patch.dict(os.environ, {paths.DATA_ENV: str(self.data)})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.git(root, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.git(root, "clone", "-q", str(self.remote), str(self.work))
        self.git(self.work, "switch", "-q", "-c", "main")
        self.write_files({
            "pi/pi_node.py": "VAL = 1\n",
            "pi/robot-infer.service": "[Service]\nExecStart=/usr/bin/python3 pi_node.py\n",
            "pi/ABOUT.md": "- 팀 파이 센서 프로그램",
            "docs/readme.txt": "hello\n",
        })
        self.first = self.commit("팀 첫 버전")
        self.git(self.work, "push", "-q", "origin", "main")
        repo.describe.cache_clear()
        sources.clear_caches()

    def git(self, folder, *arguments):
        result = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *arguments],
                                check=True, capture_output=True, text=True)
        return result.stdout.strip()

    def write_files(self, mapping):
        for rel, content in mapping.items():
            path = self.work / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def commit(self, subject):
        self.git(self.work, "add", "-A")
        self.git(self.work, "commit", "-q", "-m", subject)
        return self.git(self.work, "rev-parse", "--short=10", "HEAD")

    def test_sync_fetch_changes_pack_and_branch_switch(self):
        src = sources.ExternalGitSource(str(self.remote), "main", "pi", _allow_local=True)
        self.assertIsNone(src.latest(), "받기 전에는 로컬 캐시가 없다")

        # 깨진 임시 캐시 폴더가 남아 있어도 정리하고 정상 클론한다
        src.root.mkdir(parents=True, exist_ok=True)
        (src.root / "broken").write_text("junk", encoding="utf-8")
        synced = src.sync()
        self.assertEqual(synced, self.first)
        self.assertTrue(src.root.is_relative_to(self.data / "repos"))
        self.assertEqual(list((self.data / "repos").glob(".tmp-*")), [])
        self.assertEqual(src.label, "team-project/pi")
        self.assertEqual(src.latest()["subject"], "팀 첫 버전")
        self.assertEqual(src.latest()["checked"], True)
        self.assertEqual(src.latest()["waiting"], [])

        # pack() 결과에 robot/ 아래로 파일이 묶이고 program.json 없어도 기본값으로 통과
        self.assertEqual(src.read_program(self.first), {"needs": [], "engine": None, "min_app": None})
        self.assertEqual(src.read_about(self.first), "- 팀 파이 센서 프로그램")
        with tarfile.open(fileobj=io.BytesIO(src.pack(self.first)), mode="r:") as archive:
            names = set(archive.getnames())
            self.assertIn("robot/pi_node.py", names)
            self.assertIn("robot/robot-infer.service", names)
            self.assertNotIn("robot/docs/readme.txt", names)

        # 다른 폴더만 바뀌면 same=True, pi 폴더가 바뀌면 fetch 후 감지 + same=False
        self.write_files({"docs/readme.txt": "v2\n"})
        docs_only = self.commit("문서만 수정")
        self.git(self.work, "push", "-q", "origin", "main")
        self.assertEqual(src.latest()["commit"], self.first, "fetch 전에는 캐시만 읽는다")
        self.assertTrue(src.fetch())
        self.assertEqual(src.latest()["commit"], docs_only)
        self.assertTrue(src.changes(src.release_id(self.first), docs_only)["same"])

        self.write_files({"pi/pi_node.py": "VAL = 2\n"})
        pi_v2 = self.commit("센서 주기 개선")
        self.git(self.work, "push", "-q", "origin", "main")
        self.assertTrue(src.fetch())
        diff = src.changes(src.release_id(self.first), pi_v2)
        self.assertFalse(diff["same"])
        self.assertTrue(any("센서 주기 개선" in line for line in diff["added"]))

        # 브랜치만 바꿔도 source_id가 같아 커밋 비교가 이어진다
        self.git(self.work, "switch", "-q", "-c", "dev")
        self.write_files({"pi/pi_node.py": "VAL = 3\n"})
        dev_v3 = self.commit("dev 브랜치 개선")
        self.git(self.work, "push", "-q", "origin", "dev")
        dev_src = sources.ExternalGitSource(str(self.remote), "dev", "pi", _allow_local=True)
        self.assertEqual(dev_src.id, src.id)
        dev_src.sync()
        dev_diff = dev_src.changes(src.release_id(pi_v2), dev_v3)
        self.assertFalse(dev_diff["same"])
        self.assertFalse(dev_diff.get("target_changed", False))
        self.assertTrue(any("dev 브랜치 개선" in line for line in dev_diff["added"]))

        # 외부 저장소는 --trial을 거절한다
        with self.assertRaisesRegex(BoardError, "--trial"):
            src.trial()

    def test_missing_branch_subdir_and_service_file_handling(self):
        # 없는 브랜치 / 없는 폴더는 sync()에서 이유를 나눠 거절
        with self.assertRaisesRegex(BoardError, "브랜치"):
            sources.ExternalGitSource(str(self.remote), "nope", "pi", _allow_local=True).sync()
        with self.assertRaisesRegex(BoardError, "폴더"):
            sources.ExternalGitSource(str(self.remote), "main", "no-such-dir", _allow_local=True).sync()

        # robot-infer.service가 없는 폴더: read_program()은 예외 대신 missing_service를 돌려주고 pack()은 막는다
        self.write_files({"nosvc/app.py": "print(1)\n"})
        nosvc_commit = self.commit("서비스 파일 없는 폴더")
        self.git(self.work, "push", "-q", "origin", "main")
        src = sources.ExternalGitSource(str(self.remote), "main", "nosvc", _allow_local=True)
        src.sync()
        program = src.read_program(nosvc_commit)
        self.assertEqual(program.get("missing_service"), "nosvc/robot-infer.service")
        with self.assertRaisesRegex(BoardError, "robot-infer.service"):
            src.pack(nosvc_commit)

        # 보드 환경 점검은 예외 없이 열리고 배포만 차단된다
        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "pi@1.2.3.5"
        fake.check.return_value = {"jetson": False, "infos": [], "checks": [{"name": "저장 공간", "ok": True, "value": "10GB", "fix": ""}], "versions": []}
        fake.call.return_value = {"engine": None, "linger": True, "keeps_logs": True, "measuring": False, "good": None, "releases": [], "apps": []}
        report = ops.Ops(fake, src).read_board(nosvc_commit)
        blocked = next(item for item in report["checks"] if item["name"] == "배포할 프로그램")
        self.assertTrue((blocked["blocks_deploy"], blocked["notice"]))
        self.assertIn("robot-infer.service", blocked["value"])

    def test_root_subdir_packs_whole_repo_and_compares_commits(self):
        """설계 10 + 재검토 10 + 2-1 리뷰 1: 루트 배포 시 .으로 시작하는 파일명 보존 및 빈 경로 비교."""
        self.write_files({
            "robot-infer.service": "[Service]\nExecStart=/usr/bin/python3 main.py\n",
            "main.py": "A = 1\n",
            ".env.example": "MODE=dev\n",
            ".config/sensor.json": "{\"hz\": 50}\n",
        })
        root_v1 = self.commit("루트 첫 버전")
        self.git(self.work, "push", "-q", "origin", "main")

        src = sources.ExternalGitSource(str(self.remote), "main", "", _allow_local=True)
        src.sync()
        with tarfile.open(fileobj=io.BytesIO(src.pack(root_v1)), mode="r:") as archive:
            names = set(archive.getnames())
            self.assertIn("robot/robot-infer.service", names)
            self.assertIn("robot/main.py", names)
            self.assertIn("robot/.env.example", names)
            self.assertIn("robot/.config/sensor.json", names)
            self.assertNotIn("robot/env.example", names)
            self.assertNotIn("robot/config/sensor.json", names)
            self.assertIn("robot/pi/pi_node.py", names)
            self.assertFalse(any(".git" in name.split("/") for name in names))

        self.write_files({"main.py": "A = 2\n"})
        root_v2 = self.commit("루트 둘째 버전")
        self.git(self.work, "push", "-q", "origin", "main")
        self.assertTrue(src.fetch())
        diff = src.changes(src.release_id(root_v1), root_v2)
        self.assertFalse(diff["same"])
        self.assertTrue(any("루트 둘째 버전" in line for line in diff["added"]))
        self.assertTrue(src.changes(src.release_id(root_v2), root_v2)["same"])

    def test_corrupted_cache_with_git_objects_is_rebuilt_and_unlock_failure_is_reported(self):
        """2-1 리뷰 2: 읽기 전용 Git 객체가 들어 있는 깨진 캐시를 Windows에서도 지우고 다시 받는다."""
        src = sources.ExternalGitSource(str(self.remote), "main", "pi", _allow_local=True)
        src.sync()
        obj_files = [p for p in (src.root / "objects").rglob("*") if p.is_file()]
        self.assertTrue(obj_files, "실제 Git 객체 파일이 있어야 재현된다")

        # HEAD를 망가뜨려 유효하지 않은 캐시 상태를 만든다
        (src.root / "HEAD").write_text("corrupted\n", encoding="utf-8")
        self.assertEqual(src.sync(), self.first)
        self.assertEqual(src.latest()["subject"], "팀 첫 버전")

        # 폴더를 끝내 못 지울 때는 권한 오류가 아니라 캐시 오류로 안내한다
        (src.root / "HEAD").write_text("corrupted\n", encoding="utf-8")
        with patch.object(sources, "_remove_tree", side_effect=PermissionError("locked")):
            with self.assertRaises(BoardError) as caught:
                src.sync()
        self.assertIn("깨진 저장소 캐시", str(caught.exception))
        self.assertNotIn("접근 권한", str(caught.exception))

    def test_deleted_branch_stops_deploy_while_network_error_uses_cache(self):
        """2-1 리뷰 4: 브랜치가 지워지면 배포를 멈추고, 인터넷 끊김일 때만 마지막 캐시로 배포한다."""
        self.git(self.work, "switch", "-q", "-c", "feature")
        self.write_files({"pi/pi_node.py": "VAL = 9\n"})
        feat_commit = self.commit("임시 브랜치")
        self.git(self.work, "push", "-q", "origin", "feature")

        src = sources.ExternalGitSource(str(self.remote), "feature", "pi", _allow_local=True)
        src.sync()
        self.git(self.remote, "branch", "-D", "feature")

        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "pi@1.2.3.5"
        service = ops.Ops(fake, src)

        refreshed = service.refresh_source()
        self.assertEqual((refreshed["fetched"], refreshed["error_kind"]), (False, "branch"))
        self.assertIn("feature", refreshed["error"])
        self.assertEqual(src.latest()["fetch_error_kind"], "branch")

        with patch.object(service, "deploy") as deploy:
            with self.assertRaisesRegex(BoardError, "feature"):
                service.act("deploy", lambda _: None, feat_commit, src.id)
            deploy.assert_not_called()

        # 반대로 네트워크 끊김(시간 초과 등)일 때는 오프라인 안내 후 마지막 캐시로 배포를 진행한다
        steps = []
        with patch.object(src, "_fetch_into_cache", side_effect=sources.GitSyncError("응답 없음", kind="network")), \
                patch.object(service, "deploy", return_value={"action": "deploy", "commit": feat_commit, "ok": True}) as deploy:
            service.act("deploy", steps.append, feat_commit, src.id)
            deploy.assert_called_once()
        self.assertTrue(any("연결하지 못해 마지막으로 받은 feature 브랜치를 배포합니다" in line for line in steps))

    def test_broken_symlink_in_repo_raises_korean_board_error_not_keyerror(self):
        """2-1 리뷰 5: 대상이 없는 심볼릭 링크가 있어도 KeyError 대신 한글 안내로 막는다."""
        blob = subprocess.run(["git", "-C", str(self.work), "hash-object", "-w", "--stdin"],
                              input="no-such-target.txt", text=True, capture_output=True, check=True).stdout.strip()
        self.git(self.work, "update-index", "--add", "--cacheinfo", f"120000,{blob},pi/dangling.link")
        self.git(self.work, "commit", "-q", "-m", "깨진 링크 추가")
        bad_commit = self.git(self.work, "rev-parse", "--short=10", "HEAD")
        self.git(self.work, "push", "-q", "origin", "main")

        src = sources.ExternalGitSource(str(self.remote), "main", "pi", _allow_local=True)
        src.sync()
        with self.assertRaisesRegex(BoardError, "대상이 없는 심볼릭 링크"):
            src.pack(bad_commit)

        # 내부 대상(BuiltinTarget)도 같은 한글 안내로 막는다
        self.write_files({"targets/pi/pi_node.py": "VAL = 1\n"})
        self.git(self.work, "add", "targets/pi/pi_node.py")
        self.git(self.work, "update-index", "--add", "--cacheinfo", f"120000,{blob},targets/pi/dangling.link")
        self.git(self.work, "commit", "-q", "-m", "내부 대상 깨진 링크")
        builtin_bad = self.git(self.work, "rev-parse", "--short=10", "HEAD")
        builtin_pi = sources.BuiltinTarget("pi", repo_dir=self.work)
        with self.assertRaisesRegex(BoardError, "대상이 없는 심볼릭 링크"):
            builtin_pi.pack(builtin_bad)

    def test_missing_cache_reports_not_fetched_instead_of_missing_branch(self):
        """2-1 리뷰 6: 캐시가 없을 때는 '저장소를 아직 받지 않았습니다'로 안내한다."""
        src = sources.ExternalGitSource(str(self.remote), "main", "pi", _allow_local=True)
        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "pi@1.2.3.5"
        fake.check.return_value = {"jetson": False, "infos": [], "checks": [{"name": "저장 공간", "ok": True, "value": "10GB", "fix": ""}], "versions": []}
        fake.call.return_value = {"engine": None, "linger": True, "keeps_logs": True, "measuring": False, "good": None, "releases": [], "apps": []}
        report = ops.Ops(fake, src).read_board()
        check = next(item for item in report["checks"] if item["name"] == "배포할 프로그램")
        self.assertTrue((check["blocks_deploy"], check["notice"]))
        self.assertEqual(check["value"], "저장소를 아직 받지 않았습니다")

    def test_hanging_https_server_respects_timeout_and_releases_lock(self):
        """2-1 리뷰 3: 답하지 않는 가짜 HTTPS 서버에서 제한 시간 안에 끝나고 저장소 잠금도 바로 풀린다."""
        import socket
        import threading
        import time

        stop = threading.Event()
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        server.listen(4)
        server.settimeout(0.2)
        accepted = []

        def hold():
            while not stop.is_set():
                try:
                    conn, _ = server.accept()
                    accepted.append(conn)
                except socket.timeout:
                    continue
                except OSError:
                    break

        thread = threading.Thread(target=hold, daemon=True)
        thread.start()
        try:
            src = sources.ExternalGitSource(f"https://127.0.0.1:{port}/team/repo.git", "main", "")
            started = time.monotonic()
            with patch.object(repo, "CLONE_SECONDS", 3):
                with self.assertRaisesRegex(BoardError, "응답하지 않습니다"):
                    src.sync()
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 8.0, f"제한 시간(3초)을 크게 넘김: {elapsed:.2f}초")
            lock = repo.repo_lock(src.root)
            self.assertTrue(lock.acquire(blocking=False), "시간 초과 뒤 저장소 잠금이 풀려 있어야 한다")
            lock.release()
        finally:
            stop.set()
            for conn in accepted:
                try:
                    conn.close()
                except OSError:
                    pass
            server.close()
            thread.join(timeout=2)

    def test_offline_fetch_keeps_last_cache_and_does_not_overwrite_global_checked(self):
        src = sources.ExternalGitSource(str(self.remote), "main", "pi", _allow_local=True)
        src.sync()
        prev_global = repo._checked
        try:
            repo._checked = True
            # 원격 저장소를 지워 오프라인/연결 실패 상황 재현
            import shutil
            shutil.rmtree(self.remote, ignore_errors=True)
            self.assertFalse(src.fetch())
            self.assertEqual(src.latest()["commit"], self.first)
            self.assertFalse(src.latest()["checked"])
            self.assertTrue(repo._checked, "외부 저장소 fetch 실패가 EdgeDeck 저장소 checked 상태를 덮어쓰면 안 된다")
        finally:
            repo._checked = prev_global

    def test_switched_target_keeps_old_release_origin_label_and_subject(self):
        """설계 8: 다른 대상으로 바꾼 뒤에도 옛 버전의 저장소 이름과 캐시된 제목을 알 수 있다."""
        ext = sources.ExternalGitSource(str(self.remote), "main", "pi", _allow_local=True)
        ext.sync()
        rid = ext.release_id(self.first)

        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "pi@1.2.3.5"
        fake.call.return_value = {
            "current": rid, "running": True, "running_seconds": 60, "jetson": False,
            "power_mode": None, "power_modes": [], "rollback_to": None,
            "runs": [], "history": [{"action": "deploy", "commit": rid, "before": None, "ok": True, "ts": 100.0}],
        }
        pi_builtin = sources.BuiltinTarget("pi")
        state = ops.Ops(fake, pi_builtin).read_state()
        self.assertEqual(state["current"]["source"], ext.id)
        self.assertEqual(state["current"]["source_label"], "team-project/pi")
        self.assertEqual(state["current"]["subject"], "팀 첫 버전")
        if state["changes"] is not None:
            self.assertTrue(state["changes"].get("target_changed"))
            self.assertEqual(state["changes"].get("from_label"), "team-project/pi")


class BrokenSourceProtectionTest(unittest.TestCase):
    """재검토 3: 읽지 못하는 외부 설정이 조용히 jetson으로 바뀌지 않고 배포를 막는다."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name) / "data"
        for patcher in (patch.dict(os.environ, {paths.DATA_ENV: str(data)}), patch.object(store, "legacy_files", lambda: [])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_corrupted_external_source_is_preserved_and_blocks_deploy(self):
        bad_source = {"kind": "git", "url": "http://insecure.example/team/repo.git", "branch": "main", "subdir": "pi"}
        paths.settings().parent.mkdir(parents=True)
        paths.settings().write_text(json.dumps({
            "format": 3, "board": "j@1.1.1.1",
            "boards": [{"address": "j@1.1.1.1", "label": "Jetson", "source": bad_source}],
        }), encoding="utf-8")

        # 다른 설정(paused)을 저장해도 원래 잘못된 source 필드가 지워지지 않는다
        store.set_paused("j@1.1.1.1", True)
        self.assertEqual(store.get_source("j@1.1.1.1"), bad_source)

        src = sources.source_from_config(store.get_source("j@1.1.1.1"))
        self.assertIsInstance(src, sources.BrokenSource)
        self.assertIsNone(src.latest())

        fake = MagicMock(spec=boards.Board)
        fake.demo, fake.name = False, "j@1.1.1.1"
        fake.check.return_value = {"jetson": True, "infos": [], "checks": [{"name": "저장 공간", "ok": True, "value": "10GB", "fix": ""}], "versions": []}
        fake.call.return_value = {"engine": None, "linger": True, "keeps_logs": True, "measuring": False, "good": None, "releases": [], "apps": []}
        service = ops.Ops(fake, src)
        # 보드 환경 화면은 열리되 배포가 막힌다
        report = service.read_board()
        blocked = next(item for item in report["checks"] if item["name"] == "배포할 프로그램")
        self.assertTrue((blocked["blocks_deploy"], blocked["notice"]))
        self.assertIn("다시 설정", blocked["value"])

        with self.assertRaisesRegex(BoardError, "다시 설정"):
            service.deploy(lambda _: None, {"commit": "a" * 10})
        with self.assertRaisesRegex(BoardError, "다시 설정"):
            service.act("deploy", lambda _: None)
        fake.send_release.assert_not_called()


if __name__ == "__main__":
    unittest.main()
