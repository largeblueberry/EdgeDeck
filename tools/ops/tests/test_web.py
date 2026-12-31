"""화면이 모두 닫혔을 때만 꺼지는지 본다."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import web


class FaqTest(unittest.TestCase):
    def test_every_question_has_an_answer(self):
        faq = web.read_faq()
        self.assertGreater(len(faq), 3)
        for item in faq:
            self.assertTrue(item["question"] and item["answer"], item)


class OpenPagesTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        patcher = patch.object(web.time, "monotonic", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pages = web.OpenPages()

    def test_waits_for_the_first_page(self):
        self.assertFalse(self.pages.all_closed())
        self.now += web.FIRST_OPEN_SECONDS
        self.assertTrue(self.pages.all_closed())

    def test_stays_while_one_of_two_pages_is_open(self):
        with self.pages:
            with self.pages:
                pass
            self.now += 3600
            self.assertFalse(self.pages.all_closed())
        self.now += web.CLOSE_SECONDS
        self.assertTrue(self.pages.all_closed())

    def test_refresh_does_not_close(self):
        with self.pages:
            pass
        self.now += web.CLOSE_SECONDS - 1
        with self.pages:
            self.now += 3600
            self.assertFalse(self.pages.all_closed())



class SessionTest(unittest.TestCase):
    """첫 화면, 예시, 내 보드 사이를 프로그램을 다시 켜지 않고 옮긴다. 진짜 보드와 실제 설정 파일은 쓰지 않는다."""

    def setUp(self):
        import os
        import tempfile
        import threading
        from unittest.mock import MagicMock, patch

        import boards
        import connect
        import session
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        import store
        for patcher in (patch.dict(os.environ, {"JETSON_OPS_DATA": folder.name}), patch.object(store, "legacy_files", lambda: [])):
            patcher.start()  # 실제 설정과 저장소의 예전 주소 파일을 읽지도 쓰지도 않는다
            self.addCleanup(patcher.stop)
        self.made, self.restarted = [], []

        def make_board(address):
            board = MagicMock(spec=boards.Board)
            board.name, board.demo = address, False
            self.made.append(address)
            return board

        def make_demo(scene):
            board = MagicMock(spec=boards.Board)
            board.name, board.demo = "예시 보드", True
            return board

        self.session = session.Session(make_board=make_board, make_demo=make_demo)
        self.job = web.Job()
        self.looked, self.found = [], {"state": "ready", "message": "", "host": "pi", "model": "Raspberry Pi 4"}

        def look(address):
            self.looked.append(address)
            return self.found
        self.connector = connect.Connector(self.session, look=look, show=lambda *_: self.fail("창을 열 일이 아니다"), wait=0.01)
        self.server = web.Server(("127.0.0.1", 0), None)
        port = self.server.server_port
        self.server.RequestHandlerClass = web.make_handler(self.session, port, self.job, web.OpenPages(), lambda: self.restarted.append(1), self.connector)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{port}"

    def request(self, path, body=None, header=True, board=None):
        """board는 이 창이 보고 있는 보드. 적지 않으면 지금 보드를 보고 있는 창이다."""
        import json
        import urllib.error
        import urllib.parse
        import urllib.request
        data = None if body is None else json.dumps(body).encode()
        headers = {"X-Board": urllib.parse.quote(board or self.session.active_key(), safe=""), **({"X-Ops": "1"} if header else {})}
        request = urllib.request.Request(self.base + path, data, headers, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_first_screen_has_no_board(self):
        status, body = self.request("/api/state")
        self.assertEqual((status, body["setup"]), (409, True), "화면은 이 답을 받으면 첫 화면을 보여 준다")
        self.assertEqual(self.request("/api/session")[1]["mode"], "setup")

    def test_demo_and_back_without_restart(self):
        self.assertEqual(self.request("/api/session", {"mode": "demo"})[1]["mode"], "demo")
        self.assertEqual(self.session.current()[0], "demo")
        self.assertEqual(self.request("/api/session", {"mode": "setup"})[1]["mode"], "setup")
        self.assertEqual(self.restarted, [], "화면을 바꾸려고 프로그램을 다시 켜지 않는다")

    def test_new_address_is_saved_and_used_at_once(self):
        import store
        status, body = self.request("/api/session", {"mode": "board", "address": " me@192.168.0.11 "})
        self.assertEqual((status, body["mode"], body["board"]), (200, "board", "me@192.168.0.11"))
        self.assertEqual(store.load_address(), "me@192.168.0.11")
        self.assertEqual(self.made, ["me@192.168.0.11"])
        self.assertEqual(self.restarted, [])

    def test_wrong_address_changes_nothing(self):
        import store
        self.request("/api/session", {"mode": "demo"})
        self.assertEqual(self.request("/api/session", {"mode": "board", "address": "-oProxyCommand=x"})[0], 400)
        self.assertEqual(self.request("/api/session", {"mode": "board", "address": "me@192.168.0.11"}, header=False)[0], 403,
                         "다른 웹사이트는 바꿀 수 없다")
        self.assertEqual((self.session.current()[0], store.load_address(), self.made), ("demo", "", []))

    def test_session_switch_clears_finished_job(self):
        """옛 보드에서 끝난 배포 결과가 새 보드로 바꾼 뒤 새로고침 때 뜨면 안 된다."""
        import time
        self.request("/api/session", {"mode": "demo"})
        self.job.start(lambda say: {"action": "stop", "commit": "a" * 10, "ok": True})
        for _ in range(50):
            if not self.job.read()["running"]:
                break
            time.sleep(0.02)
        self.assertEqual(self.request("/api/job")[1]["ok"], True)
        self.request("/api/session", {"mode": "board", "address": "me@192.168.0.11"})
        job = self.request("/api/job")[1]
        self.assertEqual((job["ok"], job["message"]), (None, ""))

    def test_delete_run_endpoint(self):
        self.assertEqual(self.request("/api/delete-run", {"run": "20261218-100000-aaaa"})[0], 409, "첫 화면에서는 지울 보드가 없다")
        self.request("/api/session", {"mode": "board", "address": "me@192.168.0.11"})
        _, current_ops = self.session.current()
        current_ops.board.call.return_value = {"ok": True, "deleted": "20261218-100000-aaaa"}
        self.assertEqual(self.request("/api/delete-run", {"run": "20261218-100000-aaaa"}, header=False)[0], 403,
                         "다른 웹사이트는 지울 수 없다")
        self.assertEqual(self.request("/api/delete-run", {"run": "../bad"})[0], 400)
        status, body = self.request("/api/delete-run", {"run": "20261218-100000-aaaa"})
        self.assertEqual((status, body), (200, {"ok": True, "deleted": "20261218-100000-aaaa"}))
        args, kwargs = current_ops.board.call.call_args
        self.assertEqual((args[0], args[1], kwargs["timeout"]), ("delete-run", "20261218-100000-aaaa", 30))
        self.assertTrue(args[2], "지운 사람(또는 노트북 이름)이 함께 넘어간다")

    def test_multi_board_grid_select_and_remove(self):
        """보드 현황 Grid는 각 보드의 brief만 읽고, 카드를 고르면 보드별 Ops 풀을 재활용한다."""
        from errors import Unreachable
        # 예시 화면에서는 서버에서도 보드 추가를 막는다
        self.request("/api/session", {"mode": "demo"})
        self.assertEqual(self.request("/api/connect", {"address": "jetson@192.168.0.50", "label": "Orin Nano"})[0], 400)
        self.request("/api/session", {"mode": "setup"})

        self.session.add_board("jetson@192.168.0.50", "Orin Nano")
        added = self.request("/api/session")[1]
        self.assertEqual((added["mode"], added["board_count"]), ("board", 1))
        self.session.add_board("pi@192.168.0.51", "Pi 4")

        ops_jetson = self.session._get_or_create_ops("jetson@192.168.0.50")
        ops_jetson.board.call.return_value = {
            "current": "aaaaaaaaaa", "running": True, "running_seconds": 30, "jetson": True,
            "runs": [{"release": "aaaaaaaaaa", "fps": 30, "power_mode": "25W", "samples": 1000, "window_seconds": 45,
                      "fps_actual": 30.0, "recent_skipped": 0, "skipped_after_warmup": 0, "mean_ms": 16.3, "p99_ms": 16.6,
                      "temp_c": 45.0, "mem_free_mb": 4000, "gpu_mhz": 306, "silent_seconds": 0.3, "same_boot": True,
                      "boot_ended_cleanly": None, "last_event": "frame", "last_ts": 1000.0, "reason": None, "system_lines": []}],
            "history": [{"action": "deploy", "commit": "aaaaaaaaaa", "ok": True, "ts": 0}],
        }
        ops_pi = self.session._get_or_create_ops("pi@192.168.0.51")
        ops_pi.board.call.side_effect = Unreachable("보드에 연결할 수 없습니다.")

        status, grid = self.request("/api/boards")
        self.assertEqual(status, 200)
        self.assertEqual([(b["label"], b["reachable"], b["level"], b["summary"]) for b in grid["boards"]],
                         [("Orin Nano", True, "ok", "정상으로 돌고 있습니다"), ("Pi 4", False, "bad", "연결 안 됨")])

        # 보드 전환 후 다시 돌아와도 기존 Ops를 재활용한다(make_board 중복 호출 없음)
        self.request("/api/session", {"mode": "board", "address": "pi@192.168.0.51"})
        self.request("/api/session", {"mode": "board", "address": "jetson@192.168.0.50"})
        self.assertEqual(self.made.count("jetson@192.168.0.50"), 1)

        # 선택된 보드를 빼면 남은 보드로, 마지막 보드까지 빼면 첫 화면으로
        self.assertEqual(self.request("/api/boards/remove", {"address": "jetson@192.168.0.50"})[1]["board"], "pi@192.168.0.51")
        self.assertEqual(self.request("/api/boards/remove", {"address": "pi@192.168.0.51"})[1]["mode"], "setup")


    def test_disconnected_board_is_never_contacted(self):
        address = "jetson@192.168.0.50"
        self.session.add_board(address, "Orin Nano")
        board = self.session.current()[1].board
        body = {"address": address, "connected": ""}
        self.assertEqual(self.request("/api/boards/connection", body, header=False)[0], 403)
        status, session = self.request("/api/boards/connection", body)
        self.assertEqual((status, session["mode"], session["paused"], session["board_count"]), (200, "board", True, 1))

        for path, sent in (("/api/state", None), ("/api/board", None), ("/api/run/1", None), ("/api/log/1", None), ("/api/ask/1", None),
                           ("/api/do/stop", {}), ("/api/do/deploy", {"commit": "a"}), ("/api/mode", {"mode": "25W", "password": "x"}),
                           ("/api/delete-run", {"run": "1"}), ("/api/terminal", {}), ("/api/camera", {}), ("/api/open-lab", {})):
            self.assertEqual(self.request(path, sent)[0], 409, path)
        card, = self.request("/api/boards")[1]["boards"]
        self.assertEqual((card["paused"], card["summary"]), (True, "연결 해제됨"))
        self.assertEqual(board.method_calls, [], "해제한 보드에는 한 번도 접속하지 않는다")

        self.assertFalse(self.request("/api/boards/connection", {"address": address, "connected": True})[1]["paused"], "참/거짓 값으로 보내도 된다")
        board.check_camera.return_value = {"cameras": [], "steps": []}
        self.assertEqual(self.request("/api/camera", {}), (200, {"cameras": [], "steps": []}))

    def test_window_showing_another_board_cannot_touch_this_one(self):
        """창 1은 A를 보는 중인데 창 2가 B를 골랐다. 창 1의 멈추기가 B를 멈추면 안 된다."""
        a, b = "jetson@192.168.0.50", "pi@192.168.0.51"
        self.request("/api/session", {"mode": "board", "address": a})
        self.request("/api/session", {"mode": "board", "address": b})
        board = self.session.current()[1].board
        for path, sent in (("/api/state", None), ("/api/board", None), ("/api/run/1", None), ("/api/ask/1", None),
                           ("/api/do/stop", {}), ("/api/do/start", {}), ("/api/do/rollback", {}), ("/api/do/deploy", {"commit": "a"}),
                           ("/api/mode", {"mode": "25W", "password": "x"}), ("/api/delete-run", {"run": "1"}), ("/api/camera", {}),
                           ("/api/terminal", {}), ("/api/editor", {}), ("/api/open-lab", {}), ("/api/ask", {"tool": "x", "run": "1", "text": "x"})):
            status, answer = self.request(path, sent, board=a)
            self.assertEqual((status, answer.get("moved")), (412, True), f"{path}: 409면 화면이 이유를 보여 주지 않는다")
        self.assertEqual(board.method_calls, [], "보고 있지 않은 보드에는 아무것도 하지 않는다")
        self.assertFalse(self.job.read()["running"])

        board.call.return_value = {"action": "stop", "commit": "a" * 10, "ok": True}
        self.assertEqual(self.request("/api/do/stop", {}, board=b)[0], 202, "보고 있는 보드는 멈춘다")

    def test_action_without_a_board_is_refused(self):
        import urllib.error
        import urllib.request
        self.request("/api/session", {"mode": "demo"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(urllib.request.Request(self.base + "/api/do/stop", b"{}", {"X-Ops": "1"}))
        self.assertEqual(caught.exception.code, 412)
        caught.exception.close()

    def test_one_strange_board_does_not_hide_the_others(self):
        self.session.add_board("a@192.168.0.50", "이상한 보드")
        self.session.add_board("b@192.168.0.51", "멀쩡한 보드")
        self.session._get_or_create_ops("a@192.168.0.50").board.call.return_value = {"current": "a"}
        self.session._get_or_create_ops("b@192.168.0.51").board.call.return_value = {"current": None, "running": False, "runs": [], "history": []}
        status, grid = self.request("/api/boards")
        self.assertEqual((status, [(card["level"], card["summary"]) for card in grid["boards"]]),
                         (200, [("bad", "상태를 읽지 못했습니다"), ("idle", "아직 배포한 버전이 없습니다")]))
        with patch("sys.stderr"):
            self.assertEqual(self.request("/api/state")[0], 500, "답 없이 끊으면 화면은 앱이 꺼진 줄 안다")

    def test_window_closed_while_answering_is_not_an_error(self):
        """새로 고치면 답하던 연결이 끊긴다. 오류로 적거나 끊긴 연결에 다시 답하지 않는다."""
        self.session.add_board("a@192.168.0.50")
        replies = []

        def closed(handler, status, *_):
            replies.append(status)
            raise ConnectionAbortedError
        with patch.object(self.server.RequestHandlerClass, "reply", closed), patch.object(web.traceback, "print_exc") as printed, \
                patch("ops.Ops.read_state", return_value={}), self.assertRaises(OSError):
            self.request("/api/state")
        self.assertEqual(replies, [200])
        printed.assert_not_called()

    def test_disconnect_survives_restart_and_adding_again_connects(self):
        import session
        address = "jetson@192.168.0.50"
        self.session.add_board(address)
        self.request("/api/boards/connection", {"address": address, "connected": ""})
        self.assertTrue(session.Session.from_settings(make_board=lambda _: None).is_paused(), "앱을 다시 켜도 해제한 채로 있다")
        self.session.add_board(address)
        self.assertFalse(self.session.is_paused())

    def test_board_is_saved_only_after_it_answers(self):
        import time
        import store

        def finished():
            for _ in range(200):
                state = self.request("/api/connect")[1]
                if not state["running"]:
                    return state
                time.sleep(0.01)
        self.assertEqual(self.request("/api/connect", {"address": "me@192.168.0.11"}, header=False)[0], 403)
        self.assertEqual(self.request("/api/connect", {"address": "-oProxyCommand=x"})[0], 400)
        self.assertEqual(self.looked, [])

        ready, self.found = self.found, {"state": "failed", "message": "꺼져 있습니다", "host": "", "model": ""}
        self.assertEqual(self.request("/api/connect", {"address": "me@192.168.0.11"})[0], 202)
        self.assertEqual((finished()["message"], store.load_boards()), ("꺼져 있습니다", []))

        self.found = ready
        self.request("/api/connect", {"address": "me@192.168.0.11", "label": "내 파이"})
        self.assertEqual(finished()["state"], "done")
        self.assertEqual(self.request("/api/session")[1]["label"], "내 파이")
        self.request("/api/connect", {"address": "me@192.168.0.11"})
        finished()
        self.assertEqual(store.load_boards(), [{"address": "me@192.168.0.11", "label": "내 파이"}], "다시 연결해도 이름을 지우지 않는다")

    def test_nothing_else_moves_while_connecting(self):
        with self.connector._lock:
            self.connector._state["running"] = True
        for path, body in (("/api/update", {}), ("/api/session", {"mode": "demo"}), ("/api/connect", {"address": "me@192.168.0.11"}),
                           ("/api/boards/remove", {"address": "a@b"}), ("/api/boards/connection", {"address": "a@b"}),
                           ("/api/boards/source", {"address": "a@b", "target": "pi"}),
                           ("/api/delete-run", {"run": "1"}), ("/api/mode", {"mode": "25W", "password": "x"}), ("/api/do/deploy", {"commit": "a"}),
                           ("/api/do/rollback", {}), ("/api/do/start", {}), ("/api/do/stop", {})):
            status, answer = self.request(path, body)
            self.assertEqual(status, 423, f"{path}: 409면 화면이 없는 작업을 따라가느라 이유를 보여 주지 않는다")
            self.assertIn("연결", answer["error"])

    def test_unknown_or_demo_board_cannot_be_disconnected(self):
        self.assertEqual(self.request("/api/boards/connection", {"address": "a@192.168.0.9", "connected": ""})[0], 400)
        self.request("/api/session", {"mode": "demo"})
        self.assertEqual(self.request("/api/boards/connection", {"address": "demo-ok", "connected": ""})[0], 400)

    def test_board_source_endpoint_validates_and_guards_busy_or_moved(self):
        import store
        import time
        a, b = "jetson@192.168.0.50", "pi@192.168.0.51"
        self.request("/api/session", {"mode": "demo"})
        self.assertEqual(self.request("/api/boards/source", {"address": "demo-ok", "target": "pi"})[0], 400)
        self.request("/api/session", {"mode": "setup"})
        self.session.add_board(a, "Orin Nano")
        self.session.add_board(b, "Pi 4", select=True)

        self.assertEqual(self.request("/api/boards/source", {"address": b, "target": "pi"}, header=False)[0], 403)
        self.assertEqual(self.request("/api/boards/source", {"address": b, "target": "unknown"})[0], 400)
        self.assertEqual(self.request("/api/boards/source", {"address": "none@1.2.3.4", "target": "pi"})[0], 400)
        # 다른 창에서 보드를 바꿨으면 412로 거절
        self.assertEqual(self.request("/api/boards/source", {"address": a, "target": "pi"}, board=a)[0], 412)

        status, body = self.request("/api/boards/source", {"address": b, "target": "pi"})
        self.assertEqual((status, body["source"]["id"]), (200, "pi"))
        self.assertEqual(store.get_source(b), {"kind": "builtin", "target": "pi"})
        self.assertEqual(self.session.current()[1].source.id, "pi")

        # 작업 진행 중에는 대상 변경을 막는다(409)
        with self.job._lock:
            self.job._state["running"] = True
        try:
            self.assertEqual(self.request("/api/boards/source", {"address": b, "target": "jetson"})[0], 409)
        finally:
            with self.job._lock:
                self.job._state["running"] = False

        # seen_source가 다르면 배포를 거절한다 (리뷰 5)
        self.assertEqual(self.request("/api/do/deploy", {"commit": "a" * 10, "source": "jetson"})[0], 202)
        for _ in range(50):
            job = self.request("/api/job")[1]
            if not job["running"]:
                break
            time.sleep(0.02)
        self.assertEqual(job["ok"], False)
        self.assertIn("배포 대상이 바뀌어", job["message"])
        self.session.current()[1].board.send_release.assert_not_called()

    def test_external_git_source_api_rechecks_busy_and_moved_after_sync_and_fetches(self):
        """Step 2-1: 외부 Git 설정 저장·거절, sync 도중 409/412 재검사, /api/source/fetch 동작을 검증한다."""
        import sources
        import store

        a, b = "jetson@192.168.0.50", "pi@192.168.0.51"
        self.session.add_board(a, "Orin Nano")
        self.session.add_board(b, "Pi 4", select=True)

        # 주소·토큰 오류는 sync 전 400으로 거절되고 설정을 바꾸지 않는다
        for bad in (
            {"kind": "git", "url": "https://user:token@github.com/team/repo.git", "branch": "main", "subdir": "pi"},
            {"kind": "git", "url": "-oProxyCommand=x", "branch": "main", "subdir": ""},
            {"kind": "git", "url": "https://github.com/team/repo.git", "branch": "-bad", "subdir": ""},
            {"kind": "git", "url": "https://github.com/team/repo.git", "branch": "main", "subdir": "../pi"},
        ):
            self.assertEqual(self.request("/api/boards/source", {"address": b, "source": bad})[0], 400, bad)
        self.assertEqual(store.get_source(b), {"kind": "builtin", "target": "jetson"})

        valid = {"kind": "git", "url": "https://github.com/team/factory.git", "branch": "main", "subdir": "pi"}

        # 재검토 4: sync가 도는 동안 배포(Job)가 시작되면 저장하지 않고 409를 돌려준다
        def start_job_during_sync(self_src):
            with self.job._lock:
                self.job._state["running"] = True

        try:
            with patch.object(sources.ExternalGitSource, "sync", start_job_during_sync):
                self.assertEqual(self.request("/api/boards/source", {"address": b, "source": valid})[0], 409)
            self.assertEqual(store.get_source(b), {"kind": "builtin", "target": "jetson"})
        finally:
            with self.job._lock:
                self.job._state["running"] = False

        # 재검토 4: sync가 도는 동안 다른 창이 보드를 바꾸면 저장하지 않고 412를 돌려준다
        def switch_board_during_sync(self_src):
            self.session.use_board(a, save=False)

        with patch.object(sources.ExternalGitSource, "sync", switch_board_during_sync):
            status, body = self.request("/api/boards/source", {"address": b, "source": valid}, board=b)
            self.assertEqual((status, body.get("moved")), (412, True))
        self.assertEqual(store.get_source(b), {"kind": "builtin", "target": "jetson"})

        # 다시 b를 선택하고 정상 저장
        self.session.use_board(b, save=False)
        with patch.object(sources.ExternalGitSource, "sync", return_value="1234567890"):
            status, body = self.request("/api/boards/source", {"address": b, "source": valid})
        self.assertEqual(status, 200)
        self.assertEqual(body["source"]["kind"], "git")
        self.assertEqual(body["source"]["label"], "factory/pi")
        self.assertEqual(store.get_source(b), valid)

        # /api/source/fetch: 외부 저장소면 fetch 실행, 내부 대상이면 fetch 안 함, 다른 창이면 412
        self.assertEqual(self.request("/api/source/fetch", {}, board=a)[0], 412)
        with patch.object(sources.ExternalGitSource, "fetch", return_value=True) as ext_fetch, \
                patch.object(sources.ExternalGitSource, "latest", return_value={"commit": "1234567890", "subject": "ok"}):
            status, fetched = self.request("/api/source/fetch", {})
            self.assertEqual((status, fetched["external"], fetched["fetched"]), (200, True, True))
            ext_fetch.assert_called_once()

        self.session.use_board(a, save=False)
        with patch.object(sources.BuiltinTarget, "fetch") as builtin_fetch:
            status, fetched = self.request("/api/source/fetch", {})
            self.assertEqual((status, fetched["external"], fetched["fetched"]), (200, False, False))
            builtin_fetch.assert_not_called()


class BundledPythonTest(unittest.TestCase):
    """설치 파일의 Python은 실행한 파일의 폴더를 모듈 경로에 넣지 않는다(python314._pth). -I가 같은 조건을 만든다.

    Jetson Ops가 새 프로그램으로 여는 파일은 이 조건에서도 이웃 모듈을 불러와야 한다.
    """

    def test_lab_finds_its_modules(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, "-I", "-c", "import runpy, sys; runpy.run_path(sys.argv[1], run_name='check')", str(web.LAB)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
