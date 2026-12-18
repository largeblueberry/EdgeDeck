"""임시 폴더에 GitHub 역할을 하는 저장소와 두 사람의 노트북을 만들어 본다. 인터넷은 쓰지 않는다."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import repo


class RepoTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # 윈도우에서는 git 파일이 읽기 전용이다
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.writer, self.reader = root / "writer", root / "reader"
        self.git(root, "init", "-q", "--bare", "-b", "main", "github")
        self.git(root, "clone", "-q", "github", "writer")
        self.git(self.writer, "switch", "-q", "-c", "main")
        self.commit("첫 버전")
        self.git(self.writer, "push", "-q", "origin", "main")
        self.git(root, "clone", "-q", "github", "reader")
        patcher = patch.object(repo, "REPO", self.reader)
        patcher.start()
        self.addCleanup(patcher.stop)
        for cached in (repo.describe, repo.changes):
            cached.cache_clear()

    def git(self, folder, *arguments):
        subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *arguments], check=True, capture_output=True)

    def commit(self, subject, folder=None, where="robot/a.txt"):
        folder = folder or self.writer
        (folder / where).parent.mkdir(parents=True, exist_ok=True)
        (folder / where).write_text(subject, encoding="utf-8")
        self.git(folder, "add", ".")
        self.git(folder, "commit", "-q", "-m", subject)

    def publish(self, subject, where="robot/a.txt"):
        self.commit(subject, where=where)
        self.git(self.writer, "push", "-q", "origin", "main")

    def test_main_is_deployed_from_any_branch(self):
        self.git(self.reader, "switch", "-q", "-c", "dev")
        self.commit("개발 중", self.reader)
        self.publish("둘째 버전")
        self.assertTrue(repo.fetch())
        latest = repo.latest()
        self.assertEqual((latest["subject"], len(latest["waiting"])), ("둘째 버전", 1))
        trial = repo.trial()
        self.assertEqual(trial["subject"], "개발 중")
        self.assertEqual((repo.is_trial(trial["commit"]), repo.is_trial(latest["commit"])), (True, False))

    def test_merge_is_shown_by_its_pull_request_title(self):
        self.git(self.reader, "commit", "-q", "--allow-empty", "-m", "Merge pull request #1 from a/dev", "-m", "로그 고침")
        self.assertEqual(repo.describe(repo.git("rev-parse", "HEAD"))["subject"], "로그 고침")

    def test_program_tells_what_it_needs(self):
        old = repo.read_program(repo.latest()["commit"])
        self.assertEqual(old["needs"], ["tensorrt"], "적어 두기 전의 버전은 모두 TensorRT를 썼다")
        (self.reader / "robot/program.json").write_text('{"needs": []}', encoding="utf-8")
        self.commit("센서 프로그램", self.reader)
        self.assertEqual(repo.read_program(repo.trial()["commit"]), {"needs": [], "engine": None, "min_app": None})
        for wrong in ('{"engine": "../../a"}', '{"needs": "tensorrt"}', "[]", "{", '{"min_app": "새것"}'):
            (self.reader / "robot/program.json").write_text(wrong, encoding="utf-8")
            self.commit(wrong, self.reader)
            with self.assertRaises(repo.BoardError, msg=wrong):
                repo.read_program(repo.trial()["commit"])

    def test_trial_needs_a_commit(self):
        (self.reader / "robot/a.txt").write_text("고치는 중", encoding="utf-8")
        with self.assertRaises(repo.BoardError):
            repo.trial()

    def test_unknown_commit_is_not_called_a_trial(self):
        self.assertFalse(repo.is_trial("0123456789"))

    def test_update(self):
        self.assertEqual(repo.find_update()["new"], [])
        self.publish("로봇 코드만 고침")
        self.assertEqual(repo.find_update()["new"], [], "robot/만 바뀌면 앱을 다시 켤 일이 없다. 배포할 새 버전으로만 보인다")
        self.publish("앱 고침", where="tools/ops/a.py")
        self.assertEqual(repo.find_update()["new"], [f"{repo.git('rev-parse', '--short=7', repo.MAIN)} 앱 고침"])
        repo.update()
        self.assertEqual((self.reader / "tools/ops/a.py").read_text(encoding="utf-8"), "앱 고침")
        self.assertEqual((self.reader / "robot/a.txt").read_text(encoding="utf-8"), "로봇 코드만 고침", "받을 때는 둘 다 받는다")

    def test_update_keeps_local_work(self):
        self.publish("둘째 버전", where="tools/ops/a.py")
        (self.reader / "robot/a.txt").write_text("내가 고친 것", encoding="utf-8")
        self.assertTrue(repo.find_update()["blocked"])
        with self.assertRaises(repo.BoardError):
            repo.update()
        self.assertEqual((self.reader / "robot/a.txt").read_text(encoding="utf-8"), "내가 고친 것")

    def test_version_shows_number_and_commit(self):
        """나눠 준 사람끼리 같은 버전인지 번호와 커밋으로 맞춰 본다. main이 아니면 브랜치를 함께 적는다."""
        with patch.object(repo, "VERSION", self.reader / "VERSION"):
            (self.reader / "VERSION").write_text("0.1.0\n", encoding="utf-8")
            version = repo.app_version()
            self.assertEqual(version["number"], "0.1.0")
            self.assertEqual(version["text"], f"0.1.0 ({version['commit']})")
            self.git(self.reader, "switch", "-q", "-c", "dev")
            self.assertIn("dev 브랜치", repo.app_version()["text"])
            (self.reader / "VERSION").unlink()
            self.assertEqual(repo.app_version()["number"], "모름")

    def test_newer_app_is_found_by_git_not_by_number(self):
        """번호를 올리는 것을 잊어도 Git으로 안다. 모르는 커밋일 때만 번호로 비교한다."""
        mine = {**repo.app_version(), "number": "0.1.0"}
        self.assertFalse(repo.is_newer_app({"number": "0.1.0", "commit": mine["full"]}, mine), "같은 앱")
        self.publish("다른 사람이 고친 앱")
        theirs = subprocess.run(["git", "-C", str(self.writer), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertTrue(repo.is_newer_app({"number": "9.9.9", "commit": theirs}, mine), "아직 받지 않은 커밋은 번호로 본다")
        self.assertFalse(repo.is_newer_app({"number": "0.0.9", "commit": theirs}, mine))
        repo.fetch()
        self.assertTrue(repo.is_newer_app({"number": "0.1.0", "commit": theirs}, mine), "번호가 같아도 뒤의 커밋이면 새것")
        self.git(self.reader, "merge", "-q", "--ff-only", "origin/main")
        self.commit("내가 더 고친 것", self.reader)
        mine = {**repo.app_version(), "number": "0.1.0"}
        self.assertFalse(repo.is_newer_app({"number": "0.1.0", "commit": theirs}, mine), "내 것이 더 앞이다")

    def test_version_numbers_are_compared_as_numbers(self):
        self.assertGreater(repo.version_tuple("0.1.10"), repo.version_tuple("0.1.2"))
        self.assertIsNone(repo.version_tuple("새것"))

    def test_developer_is_not_asked_to_update(self):
        self.git(self.reader, "switch", "-q", "-c", "dev")
        self.publish("둘째 버전")
        self.assertEqual(repo.find_update()["new"], [])

    def test_without_internet_the_last_main_is_used(self):
        self.git(self.reader, "remote", "set-url", "origin", str(self.reader / "없는 곳"))
        self.assertEqual(repo.find_update()["new"], [])
        latest = repo.latest()
        self.assertEqual((latest["subject"], latest["checked"]), ("첫 버전", False))


if __name__ == "__main__":
    unittest.main()
