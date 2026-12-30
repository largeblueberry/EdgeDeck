"""시계를 밖에서 넣는다. 다른 코드는 time 모듈을 직접 부르지 않는다.

mono: 부팅한 뒤 흐른 시간. 뒤로 가지 않는다. 순서와 걸린 시간은 이것으로만 판단한다.
wall: 보드가 생각하는 실제 시각. 인터넷에 맞출 때 크게 뛸 수 있다. 사람이 볼 때만 쓴다.
"""
import time


class RealClock:
    def mono(self):
        return time.monotonic()

    def wall(self):
        return time.time()

    def sleep(self, seconds):
        if seconds > 0:
            time.sleep(seconds)


class FakeClock:
    """시험용. sleep()이나 advance()를 부를 때만 시간이 흐른다."""

    def __init__(self, mono=0.0, wall=0.0):
        self._mono = mono
        self._wall = wall

    def mono(self):
        return self._mono

    def wall(self):
        return self._wall

    def sleep(self, seconds):
        if seconds > 0:
            self.advance(seconds)

    def advance(self, seconds):
        if seconds < 0:
            raise ValueError("단조시계는 뒤로 가지 않는다")
        self._mono += seconds
        self._wall += seconds

    def jump_wall(self, seconds):
        """실제 시각만 뛰게 한다. 인터넷 시각에 맞춰질 때와 같다."""
        self._wall += seconds
