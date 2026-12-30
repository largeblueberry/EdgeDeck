#!/usr/bin/env python3
"""라즈베리파이 같은 Linux 보드에서 1초마다 생존 신호와 보드 상태를 기록한다.

  python3 pi_node.py --logs ~/robot/logs

TensorRT나 카메라 없이 동작하며, 배포·되돌리기·온도/메모리 추이·비정상 종료 분석을 확인하는 기본 프로그램이다.
"""
import argparse
import os
import signal
import socket
import sys
from pathlib import Path

from board_state import BoardState
from clock import RealClock
from event_log import EventLog, create_run, read_boot_id, remove_old_runs

NODE = "pi"
ALIVE_EVERY = 1.0  # 초
POLL_SLICE = 0.2  # SIGTERM을 받으면 0.2초 안에 멈추도록 짧게 나눠 잔다
TIME_SYNCED = Path("/run/systemd/timesync/synchronized")
RELEASE = Path(__file__).resolve().parent.parent / "RELEASE"  # 배포할 때 릴리스 식별자를 적어 넣는다


def run(log, clock, stop_reason, read_state=dict, interval=ALIVE_EVERY):
    """stop_reason()이 이유를 돌려줄 때까지 interval초마다 alive와 보드 상태를 남긴다."""
    next_alive = clock.mono() + interval
    while not (reason := stop_reason()):
        remaining = next_alive - clock.mono()
        if remaining > 0:
            clock.sleep(min(POLL_SLICE, remaining))
            continue
        log.write("alive", **read_state())
        now = clock.mono()
        while next_alive <= now:
            next_alive += interval
    return reason


def read_release():
    try:
        return RELEASE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return "dev"


def main():
    parser = argparse.ArgumentParser(description="라즈베리파이 생존 신호와 보드 상태를 기록한다")
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=ALIVE_EVERY)
    args = parser.parse_args()
    if not 0.2 <= args.interval <= 60:
        parser.error("--interval은 0.2에서 60 사이")

    received = []
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda n, _: received.append(signal.Signals(n).name))

    clock, boot = RealClock(), read_boot_id()
    folder = create_run(args.logs, clock, boot)
    remove_old_runs(args.logs, keep=folder)
    host = socket.gethostname() or "pi"
    log = EventLog(folder, NODE, clock, host=host, boot=boot)
    print(f"기록: {folder}", flush=True)
    invocation = os.environ.get("INVOCATION_ID")
    try:
        log.write("start", invocation=invocation, release=read_release(), time_synced=TIME_SYNCED.exists())
        reason = run(log, clock, lambda: received[0] if received else None, BoardState().read, interval=args.interval)
        log.write("stop", reason=reason)
        return 0
    except Exception as error:
        log.write("error", invocation=invocation, release=read_release(), reason=f"{type(error).__name__}: {error}")
        print(error, file=sys.stderr)
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
