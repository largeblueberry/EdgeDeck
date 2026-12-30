#!/usr/bin/env python3
"""보드 없이 화면을 본다. DemoBoard는 진짜 보드와 같은 Board 인터페이스에 지어낸 값으로 답한다.
판단과 문장과 화면은 실제 코드(ops.Ops, web)를 그대로 쓴다. 첫 화면의 "예시로 둘러보기"도 이것이다.

  python tools/ops/demo.py           잘 돌고 있는 보드. 버튼을 눌러 볼 수 있다
  python tools/ops/demo.py crash     메모리가 부족해 꺼진 보드
  python tools/ops/demo.py offline   30초마다 연결이 끊겼다 돌아오는 보드

수치는 모두 지어낸 것이다. 실제 보드에는 접속하지 않는다. 창을 닫으면 누른 것은 사라진다.
"""
import argparse
import gzip
import json
import random
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import repo
from board_side import collect_facts, good_versions
from boards import Board, explain_connection
from errors import BoardError, Unreachable

SCENES = ("ok", "crash", "offline")
PORT = 8092  # 진짜 화면(8091)과 함께 열 수 있다
FPS = 30
WORK_SECONDS = 2  # 진행 중인 모습이 보이도록 버튼마다 이만큼 걸린다
OFFLINE_EVERY = 30
MODES = {"25W": (16.0, 510), "MAXN_SUPER": (11.0, 1020)}  # 모드: (추론 ms, GPU MHz)
OOM_LINES = ["robot-infer.service: A process of this unit has been killed by the OOM killer.",
             "robot-infer.service: Main process exited, code=killed, status=9/KILL",
             "robot-infer.service: Failed with result 'oom-kill'."]


def make_events(run, seconds, misses=(), leak=False, ending=None):
    """infer_node.py가 남기는 것과 같은 모양의 기록. misses는 장면을 놓친 초, leak이면 끝 1분 동안 메모리가 바닥난다."""
    numbers, (usual, clock) = random.Random(run["run"]), MODES[run["mode"]]
    events, skipped = [], 0

    def add(event, t, **fields):
        events.append({"host": "demo", "boot": "demo", "run": run["run"], "node": "infer", "seq": len(events),
                       "mono": round(1000 + t, 6), "ts": round(run["started"] + t, 3), "event": event, **fields})

    add("start", 0, release=run["release"], engine="yolo26n_fp16.engine", tensorrt="10.3.0", fps=FPS, power_mode=run["mode"], time_synced=True)
    for second in range(int(seconds)):
        for turn in range(FPS):
            if second in misses and turn in (11, 12):
                skipped += 1
                continue
            latency = usual + numbers.random() * 1.5
            add("frame", second + turn / FPS + latency / 1000, latency_ms=round(latency, 3))
        left = seconds - second
        memory = max(60, left * 50) if leak and left < 60 else 3100
        add("alive", second + 1, frames=(second + 1) * FPS - skipped, skipped=skipped, temp_c=round(min(50, 42 + second / 60), 1),
            mem_free_mb=int(memory + numbers.random() * 30), gpu_mhz=clock)
    if ending:
        add("stop", seconds, reason=ending)
    return events


class DemoBoard(Board):
    demo = True
    name = "예시 보드"

    def __init__(self, scene="ok"):
        self.scene, self.opened, self.mode = scene, time.time(), "25W"
        commits = repo.git("log", "-3", "--format=%h", "--abbrev=10", repo.MAIN, "--", "targets/jetson", "targets/common", "robot").split()
        if len(commits) < 3:
            raise BoardError("예시에 쓸 커밋을 찾지 못했습니다. 저장소를 git clone으로 받았는지 확인하세요.")
        _, self.current, old = commits  # 가장 새것은 남겨 둔다. 배포 버튼을 눌러 볼 수 있다
        now, minute = self.opened, 60
        crashed = now - (18 if scene == "crash" else 120) * minute
        first = self._run(old, crashed - 20 * minute - 2, seconds=20 * minute, ending="SIGTERM")
        second = self._run(self.current, crashed, seconds=15 * minute, misses=(893, 896), leak=True)
        self.runs = [first, second]  # 오래된 것부터
        self.history = [self._entry("deploy", old, None, now - 300 * minute),
                        self._entry("deploy", self.current, old, now - 240 * minute, restored=old,
                                    reason="RuntimeError: 엔진이 없음: ~/robot/shared/models/yolo26n_fp16.engine"),
                        self._entry("deploy", self.current, old, crashed + 5)]
        self.running = scene != "crash"
        if self.running:
            self.runs.append(self._run(self.current, now - 12 * minute, misses=(250, 251, 480)))
            self.history.append(self._entry("start", self.current, self.current, now - 12 * minute + 5))
        # 마지막으로 정상 배포한 때와 달라진 것: 누군가 numpy를 올렸고 MCU가 빠졌다
        self.good = {"ts": crashed + 5, "commit": self.current,
                     "versions": {**self._versions(), "numpy": "1.21.5", "USB 직렬 장치(MCU)": "Arduino Uno"}}
        self.deletions = []

    def _run(self, release, started, seconds=None, **story):
        """seconds가 없으면 지금 도는 실행이다."""
        return {"run": f"{datetime.fromtimestamp(started):%Y%m%d-%H%M%S}-de30", "release": release, "started": started,
                "mode": self.mode, "seconds": seconds, "story": story, "facts": None}

    def _entry(self, action, commit, before, ts=None, reason=None, restored=None, mode=None):
        return {"ts": ts or time.time(), "boot": "demo", "action": action, "commit": commit, "before": before,
                "ok": reason is None, "reason": reason, "restored": restored, "mode": mode}

    def _events(self, run):
        return make_events(run, run["seconds"] or time.time() - run["started"], **run["story"])

    @staticmethod
    def _system_log(run):
        return [{"mono": 1000 + run["seconds"] + 0.3 + i / 100, "text": text} for i, text in enumerate(OOM_LINES)] if run["story"].get("leak") else []

    def _facts(self, run):
        """보드에서 도는 것과 같은 코드로 요약한다."""
        if run["facts"]:
            return dict(run["facts"])
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "infer.jsonl"
            file.write_text("".join(json.dumps(event) + "\n" for event in self._events(run)), encoding="utf-8")
            facts = collect_facts(file, "demo")
        facts.update(same_boot=True, silent_seconds=0.4, system_log=self._system_log(run))
        facts["system_lines"] = [line["text"] for line in facts["system_log"]]
        if run["seconds"]:
            run["facts"] = facts
        return dict(facts)

    @staticmethod
    def _version_groups():
        return {"보드": {"모델": "Orin Nano 8GB", "JetPack": "6.2.1", "L4T": "36.4.4", "운영체제": "Ubuntu 22.04.5 LTS", "USB 직렬 장치(MCU)": None},
                "GPU와 추론": {"CUDA": "12.6.68", "cuDNN": "9.3.0", "TensorRT": "10.3.0", "VPI": "3.2.4"},
                "Python": {"Python": "3.10.12", "numpy": "1.26.4", "OpenCV": "4.8.0", "PyTorch": None},
                "로봇과 컨테이너": {"ROS 2": None, "Docker": None, "jtop": "4.3.2"}}

    def _versions(self):
        return {name: value for items in self._version_groups().values() for name, value in items.items()}

    # --- 보드가 하는 답 ---

    def _rollback_target(self):
        return next((version for version in reversed(good_versions(self.history)) if version != self.current), None)

    def _brief(self):
        return {"current": self.current, "running": self.running,
                "running_seconds": time.time() - self.runs[-1]["started"] if self.running else None,
                "jetson": True,
                "runs": [self._facts(run) for run in self.runs[:-11:-1]],
                "history": [dict(entry) for entry in self.history[-10:]]}

    def _status(self):
        return {"current": self.current, "running": self.running, "power_mode": self.mode, "power_modes": list(MODES), "jetson": True,
                "result": "success", "running_seconds": time.time() - self.runs[-1]["started"] if self.running else None,
                "rollback_to": self._rollback_target(), "runs": [self._facts(run) for run in self.runs[:-11:-1]],
                "history": [dict(entry) for entry in self.history[-20:]]}

    def _report(self):
        def check(name, value, fix=""):
            return {"name": name, "ok": not fix, "value": value, "fix": fix}

        return {"board": "예시 보드 (실제 아님)", "jetson": True, "checked_at": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "ok": False, "infos": [{"name": "메모리", "value": "2.1 / 7.4 GB 사용", "used_gb": 2.1, "total_gb": 7.4},
                                        {"name": "온도", "value": "48.5 °C (가장 높은 센서: tj-thermal)", "celsius": 48.5},
                                        {"name": "저장 공간", "value": "27 / 58 GB 사용", "used_gb": 26.8, "total_gb": 58.0}, {"name": "카메라", "value": "연결 안 됨"}],
                "checks": [check("L4T 버전", "36.4.4"), check("전원 모드", self.mode, "" if self.mode == "MAXN_SUPER" else "팀 기준은 MAXN_SUPER입니다. 아래 전원 모드에서 바꿀 수 있습니다."),
                           check("TensorRT (Python)", "10.3.0"), check("CUDA 라이브러리", "/usr/local/cuda/lib64/libcudart.so"),
                           check("시각 동기화", "동기화됨"), check("저장 공간", "31.2 GB 남음")],
                "versions": [{"group": group, "name": name, "value": value}
                             for group, items in self._version_groups().items() for name, value in items.items()]}

    def _stop(self):
        if self.running:
            run = self.runs[-1]
            run["seconds"], self.running = max(1, time.time() - run["started"]), False
            run["story"]["ending"] = "SIGTERM"

    def _activate(self, action, commit, mode=None):
        before = self.current
        self._stop()
        self.current, self.running = commit, True
        self.runs.append(self._run(commit, time.time()))
        time.sleep(WORK_SECONDS)
        self.history.append(self._entry(action, commit, before, mode=mode))
        return self.history[-1]

    def _delete_run(self, run_id, who=""):
        if not re.fullmatch(r"[0-9a-f-]+", run_id):
            raise BoardError("없는 실행 번호입니다.")
        index = next((i for i, run in enumerate(self.runs) if run["run"] == run_id), None)
        if index is None:
            raise BoardError("기록을 찾을 수 없습니다. 이미 지워졌을 수 있습니다.")
        if index == len(self.runs) - 1:
            if self.running:
                raise BoardError("지금 돌고 있는 실행 기록은 지울 수 없습니다. 먼저 멈춘 뒤 지워 주세요.")
            raise BoardError("가장 최근 실행 기록은 현재 멈춤 상태의 근거라 지울 수 없습니다. 새로 실행한 뒤 지워 주세요.")
        removed = self.runs.pop(index)
        self.deletions.append({"ts": round(time.time(), 3), "run": run_id, "release": removed["release"], "who": str(who or "")[:80]})
        return {"ok": True, "deleted": run_id}

    # --- Board 인터페이스 ---

    def _maybe_offline(self):
        if self.scene == "offline" and (time.time() - self.opened) // OFFLINE_EVERY % 2:
            raise Unreachable(explain_connection(""))

    def call(self, command, *arguments, timeout=90):
        self._maybe_offline()
        if command == "brief":
            return self._brief()
        if command == "status":
            return self._status()
        if command == "preflight":
            return {"engine": {"found": True, "path": "", "tensorrt": "10.3.0"}, "linger": True, "keeps_logs": True, "measuring": False, "good": self.good, "releases": []}
        if command == "stop":
            self._stop()
            self.history.append(self._entry("stop", self.current, self.current))
        elif command == "mode" and not self.running:
            self.history.append(self._entry("mode", None, None, mode=self.mode))
        elif command == "mode":
            self._activate("mode", self.current, self.mode)
        elif command == "start":
            self._activate("start", self.current)
        elif command == "rollback":
            self._activate("rollback", self._rollback_target())
        elif command == "deploy":
            self._activate("deploy", arguments[0])
            self.good = {"ts": time.time(), "commit": arguments[0], "versions": json.loads(arguments[1])}
        elif command == "delete-run":
            return self._delete_run(*arguments)
        else:
            raise BoardError(f"예시에 없는 동작입니다: {command}")
        return self.history[-1]

    def check(self):
        self._maybe_offline()
        return self._report()

    def check_camera(self):
        self._maybe_offline()
        return {"cameras": [], "steps": [{"name": "카메라 연결", "ok": None, "value": "예시 보드라 연결된 카메라가 없습니다", "fix": ""}]}

    def send_release(self, commit, archive):
        time.sleep(WORK_SECONDS)  # 어디에도 보내지 않는다

    def read_log(self, run_id):
        run = next((run for run in self.runs if run["run"] == run_id), None)
        if not run:
            raise BoardError("기록을 찾을 수 없습니다.")
        return gzip.compress("".join(json.dumps(event) + "\n" for event in self._events(run)).encode())

    def change_power_mode(self, mode, password):
        time.sleep(WORK_SECONDS)  # 비밀번호는 보지 않고 버린다
        self.mode = mode

    def open_terminal(self):
        pass  # 예시 보드에는 접속할 곳이 없다

    def open_editor(self):
        raise BoardError("예시 보드에는 열 폴더가 없습니다. 진짜 보드를 연결하면 쓸 수 있습니다.")


def main():
    parser = argparse.ArgumentParser(description="보드 없이 예시 데이터로 화면을 본다")
    parser.add_argument("scene", nargs="?", choices=SCENES, default="ok")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    from session import Session
    import web
    try:
        session = Session.for_demo(args.scene)
        print("예시 화면을 엽니다. 실제 보드에는 접속하지 않습니다. 창을 닫으면 끝납니다.", flush=True)
        web.serve(session, args.port)
        return 0
    except BoardError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
