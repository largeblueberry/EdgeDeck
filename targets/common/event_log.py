"""한 줄에 사건 하나를 JSON으로 남긴다. 칸의 뜻은 docs/08_DEPLOY_AND_LOGS.md에 있다."""
import json
import os
import queue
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
    """기록은 모두 다른 스레드가 쓴다. 추론하는 스레드는 줄을 넘기기만 하고 파일을 건드리지 않는다.

    저장 장치에 확실히 남기는 일(fsync)이 길어지면 같은 파일에 쓰는 것도 함께 기다린다. SD 카드에서는 수십 ms가 되기도
    해서, 예전에 fsync만 다른 스레드에 맡겼을 때는 장면을 놓쳤다.
    """

    WAIT_FOR = ("start", "error", "stop")  # 시작 전이거나 곧 끝난다. 기다려서라도 확실히 남긴다
    SAVE_AT = ("alive", *WAIT_FOR)

    def __init__(self, folder, node, clock, host, boot):
        self._clock = clock
        self._common = {"host": host, "boot": boot, "run": folder.name, "node": node}
        self._seq = 0
        # buffering=1: 받은 줄은 바로 쓴다. 프로그램이 강제로 꺼져도 아직 넘기는 중이던 몇 줄만 잃는다
        self._file = open(folder / f"{node}.jsonl", "a", encoding="utf-8", buffering=1)
        self._lines = queue.SimpleQueue()
        self._failure = None
        self._writer = threading.Thread(target=self._write_in_background, daemon=True)
        self._writer.start()

    def write(self, event, **fields):
        """한 프로그램에서 한 스레드만 부른다."""
        self._raise_failure()
        record = {**self._common, "seq": self._seq, "mono": round(self._clock.mono(), 6),
                  "ts": round(self._clock.wall(), 3), "event": event, **fields}
        self._lines.put((json.dumps(record, ensure_ascii=False) + "\n", event in self.SAVE_AT, None))
        self._seq += 1
        if event in self.WAIT_FOR:
            self.flush()

    def flush(self):
        """지금까지 넘긴 줄이 모두 파일에 남을 때까지 기다린다."""
        done = threading.Event()
        self._lines.put(("", False, done))
        done.wait()
        self._raise_failure()

    def _raise_failure(self):
        # 저장 공간이 차는 것처럼 쓰지 못하게 되면, 기록 없이 계속 돌지 않고 프로그램을 멈춘다
        if self._failure:
            raise self._failure

    def _write_in_background(self):
        while (item := self._lines.get()) is not None:
            text, save, done = item
            try:
                if not self._failure:
                    self._file.write(text)
                    if save:
                        os.fsync(self._file.fileno())
            except OSError as error:
                self._failure = error
            if done:
                done.set()

    def close(self):
        self._lines.put(None)
        self._writer.join()
        self._file.close()
