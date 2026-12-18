"""화면에 그대로 보여 줄 수 있는 오류. 가장 아래층이라 다른 모듈을 import하지 않는다."""


class BoardError(Exception):
    """사람이 읽고 할 일을 알 수 있는 문장을 담는다. 보드, Git, 설정에서 모두 쓴다."""


class Unreachable(BoardError):
    """보드가 답하지 않는다. 화면이 끊긴 시간을 잴 때 다른 오류와 구분한다."""
