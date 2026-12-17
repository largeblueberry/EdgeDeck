"""한 줄에 사건 하나를 JSON으로 남긴다. 칸의 뜻은 docs/08_DEPLOY_AND_LOGS.md에 있다."""
import json
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path

BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
MAX_TOTAL_BYTES = 2 * 1024**3


def read_boot_id():
    return BOOT_ID.read_text().strip().split("-")[0]


def create_run(logs, clock, boot):
    """실행마다 새 폴더를 만든다. 시각이 뒤로 뛰어 이름이 겹치면 번호를 붙인다."""
    base = f"{datetime.fromtimestamp(clock.wall()):%Y%m%d-%H%M%S}-{boot[:4]}"
    number = 1
    while True:
        folder = logs / (base if number == 1 else f"{base}-{number}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            number += 1


def remove_old_runs(logs, keep, max_bytes=MAX_TOTAL_BYTES):
    """전체 크기가 넘으면 오래전에 쓴 실행부터 지운다. 지금 실행(keep)은 지우지 않는다."""
    runs = []
    for folder in logs.iterdir():
        files = list(folder.glob("*.jsonl"))
        if folder != keep and files:  # 우리가 만든 기록 폴더만 본다
            stats = [file.stat() for file in files]
            runs.append((max(stat.st_mtime for stat in stats), sum(stat.st_size for stat in stats), folder))
    total = sum(size for _, size, _ in runs)
    for _, size, folder in sorted(runs):
        if total <= max_bytes:
            break
        shutil.rmtree(folder)
        total -= size


class EventLog:
    def __init__(self, folder, node, clock, host, boot):
        self._clock = clock
        self._common = {"host": host, "boot": boot, "run": folder.name, "node": node}
        self._seq = 0
        # buffering=1: 한 줄마다 바로 쓴다. 프로그램이 죽어도 그 전까지의 기록이 남는다
        self._file = open(folder / f"{node}.jsonl", "a", encoding="utf-8", buffering=1)
        # 저장 장치까지 쓰는 일은 느릴 수 있어 다른 스레드에 맡긴다. 추론이 기다리지 않게 하기 위해서다
        self._wake = threading.Event()
        self._closing = False
        self._syncer = threading.Thread(target=self._sync_in_background, daemon=True)
        self._syncer.start()

    def write(self, event, **fields):
        """한 프로그램에서 한 스레드만 부른다."""
        record = {**self._common, "seq": self._seq, "mono": round(self._clock.mono(), 6),
                  "ts": round(self._clock.wall(), 3), "event": event, **fields}
        self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._seq += 1
        if event in ("error", "stop"):
            os.fsync(self._file.fileno())  # 곧 끝나므로 기다려서라도 확실히 남긴다
        elif event in ("start", "alive"):
            self._wake.set()

    def _sync_in_background(self):
        while True:
            self._wake.wait()
            self._wake.clear()
            if self._closing:
                return
            os.fsync(self._file.fileno())

    def close(self):
        self._closing = True
        self._wake.set()
        self._syncer.join()
        self._file.close()
