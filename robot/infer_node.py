#!/usr/bin/env python3
"""정해진 속도로 추론하고 기록을 남긴다. 배포와 로그를 시험하는 첫 프로그램이다.

  python3 infer_node.py --engine ~/robot/shared/models/yolo26n_fp16.engine --logs ~/robot/logs

SIGTERM이나 Ctrl+C를 받으면 이유를 남기고 끝낸다. 핵심 3번에서 ROS 2 노드로 바꾼다.
"""
import argparse
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

from board_state import BoardState
from clock import RealClock
from event_log import EventLog, create_run, read_boot_id, remove_old_runs

NODE = "infer"
ALIVE_EVERY = 1.0  # 초
TIME_SYNCED = Path("/run/systemd/timesync/synchronized")
RELEASE = Path(__file__).resolve().parent.parent / "RELEASE"  # 배포할 때 커밋 번호를 적어 넣는다


def run(infer, log, clock, fps, stop_reason, read_state=dict):
    """stop_reason()이 이유를 돌려줄 때까지 1/fps초마다 추론한다.

    1초마다 alive에 read_state()가 돌려준 보드 상태를 함께 남긴다.
    늦으면 밀린 만큼 몰아서 돌리지 않고 그 차례를 건너뛴다. 오래된 화면을 처리하는 것보다 새 화면이 낫다.
    """
    period = 1 / fps
    due = last_alive = clock.mono()
    frames = skipped = 0
    while not (reason := stop_reason()):
        clock.sleep(due - clock.mono())
        latency_ms = infer()
        frames += 1
        log.write("frame", latency_ms=round(latency_ms, 3))
        now = clock.mono()
        due += period
        while due < now:
            due += period
            skipped += 1
        if now - last_alive >= ALIVE_EVERY:
            # 추론과 같은 스레드에서 남긴다. 추론이 멈추면 alive도 멈춰야 하기 때문이다
            log.write("alive", frames=frames, skipped=skipped, **read_state())
            last_alive = now
    return reason


def read_release():
    try:
        return RELEASE.read_text().strip()
    except FileNotFoundError:
        return "dev"


def read_power_mode():
    """참고용 정보라서 읽지 못해도 프로그램을 멈추지 않는다."""
    try:
        output = subprocess.run(["nvpmodel", "-q"], capture_output=True, text=True, timeout=5).stdout
        return re.search(r"NV Power Mode: (.+)", output).group(1).strip()
    except (OSError, subprocess.TimeoutExpired, AttributeError):
        return None


def main():
    parser = argparse.ArgumentParser(description="정해진 속도로 추론하고 기록을 남긴다")
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--fps", type=float, default=30)
    args = parser.parse_args()
    if not 1 <= args.fps <= 1000:
        parser.error("--fps는 1에서 1000 사이")

    received = []
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda n, _: received.append(signal.Signals(n).name))

    clock, boot = RealClock(), read_boot_id()
    folder = create_run(args.logs, clock, boot)
    remove_old_runs(args.logs, keep=folder)
    log = EventLog(folder, NODE, clock, host="jetson", boot=boot)
    print(f"기록: {folder}", flush=True)
    # systemd가 실행마다 붙이는 번호. 이것으로 시스템 로그에서 이 실행에 대한 줄만 찾는다
    invocation = os.environ.get("INVOCATION_ID")
    try:
        if not args.engine.is_file():
            raise RuntimeError(f"엔진이 없음: {args.engine}")  # 여기서 만들지 않는다. 몇 분이 걸린다
        import tensorrt

        from inference import Inference

        inference = Inference(args.engine)
        for _ in range(5):  # 첫 추론은 약 0.1초 걸린다. 준비가 끝난 뒤에 start를 남긴다
            inference.run()
        log.write("start", invocation=invocation, release=read_release(), engine=args.engine.name, tensorrt=tensorrt.__version__, fps=args.fps,
                  power_mode=read_power_mode(), time_synced=TIME_SYNCED.exists())
        reason = run(inference.run, log, clock, args.fps, lambda: received[0] if received else None, BoardState().read)
        log.write("stop", reason=reason)
        return 0
    except Exception as error:  # 어떤 이유로 죽든 기록을 남긴다
        log.write("error", invocation=invocation, release=read_release(), reason=f"{type(error).__name__}: {error}")
        print(error, file=sys.stderr)
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
