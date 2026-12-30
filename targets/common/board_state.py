"""보드의 온도, 남은 메모리, GPU 클럭을 읽는다. 멈추거나 느려진 이유를 나중에 찾는 데 쓴다."""
import re
from pathlib import Path

THERMAL = Path("/sys/class/thermal")
MEMORY = Path("/proc/meminfo")
GPU_CLOCK = Path("/sys/class/devfreq/17000000.gpu/cur_freq")
ZONES = ("tj-thermal", "cpu-thermal")  # Jetson은 칩에서 가장 뜨거운 곳, 라즈베리파이는 CPU


def find_hottest_zone():
    """하나만 읽어 시간을 아낀다."""
    found = {}
    for zone in THERMAL.glob("thermal_zone*"):
        try:
            found[(zone / "type").read_text().strip()] = zone / "temp"
        except (OSError, ValueError, TypeError):  # 하나를 못 읽어도 나머지에서 찾는다
            pass
    return next((found[name] for name in ZONES if name in found), None)


class BoardState:
    def __init__(self):
        self._zone = find_hottest_zone()

    def read(self):
        """읽지 못한 값은 뺀다. 참고용이라 실패해도 추론을 멈추지 않는다."""
        return {name: value for name, value in (
            ("temp_c", self._try(lambda: round(int(self._zone.read_text()) / 1000, 1))),
            ("mem_free_mb", self._try(lambda: int(re.search(r"MemAvailable:\s+(\d+)", MEMORY.read_text()).group(1)) // 1024)),
            ("gpu_mhz", self._try(lambda: int(GPU_CLOCK.read_text()) // 1_000_000)),
        ) if value is not None}

    @staticmethod
    def _try(read):
        try:
            return read()
        except (OSError, ValueError, TypeError, AttributeError):  # 꺼진 센서는 TypeError로도 나온다
            return None
