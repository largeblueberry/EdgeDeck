"""보드의 상태를 "무슨 일이고, 그래서 무엇을 하면 되나"로 바꾼다. 화면과 명령이 같은 문장을 쓴다."""

# (이유에 들어 있는 글자, 쉬운 설명, 할 일). 위에서부터 처음 맞는 것을 쓴다
KNOWN_REASONS = [
    ("엔진이 없음", "보드에 모델 엔진 파일이 없습니다.", "엔진을 ~/robot/shared/models에 넣은 뒤 다시 배포하세요."),
    ("엔진을 읽지 못함", "모델 엔진이 깨졌거나 이 보드에서 만든 것이 아닙니다.", "엔진을 이 보드에서 다시 만드세요."),
    ("CUDA 오류", "GPU에서 오류가 났습니다. 메모리가 부족할 때도 나옵니다.", "다른 GPU 프로그램을 끄고 다시 시작하세요."),
    ("SyntaxError", "코드에 문법 오류가 있습니다.", "이 커밋의 코드를 고쳐 새로 커밋하세요."),
    ("ModuleNotFoundError", "필요한 파일이나 패키지가 없습니다.", "빠진 이름을 확인하세요. 코드 파일이면 커밋에서 빠졌을 수 있습니다."),
    ("ImportError", "필요한 파일이나 패키지를 불러오지 못했습니다.", "이 커밋의 import를 확인하세요."),
    ("정상 신호", "켜졌지만 제때 일을 시작하지 못했습니다.", "이 커밋에서 시작할 때 오래 걸리는 부분을 확인하세요."),
]


def explain_reason(reason):
    """(쉬운 설명, 할 일). 모르는 이유는 아는 척하지 않는다."""
    for text, meaning, action in KNOWN_REASONS:
        if text in (reason or ""):
            return meaning, action
    return "처음 보는 오류입니다.", "아래 원문을 이 커밋을 만든 사람에게 보여 주세요."


STARTING_SECONDS = 10  # 켠 지 이만큼 안 됐으면 기록이 없어도 고장이 아니다. board_side의 CHECK_SECONDS와 같다
MIN_SAMPLES = 300  # 이보다 적으면 p99가 한두 번의 느린 추론에 휘둘린다


def explain_speed(run):
    """추론 시간을 한 프레임에 쓸 수 있는 시간과 비교한다."""
    if not run or run["mean_ms"] is None or not run["fps"]:
        return None
    if run["samples"] < MIN_SAMPLES:
        return f"속도를 재는 중입니다 ({run['samples']}/{MIN_SAMPLES}장)."
    budget = 1000 / run["fps"]
    left = budget - run["p99_ms"]
    text = f"초당 {run['fps']:g}장이면 한 장에 {budget:.0f} ms를 쓸 수 있습니다. 추론은 느릴 때도 {run['p99_ms']:.0f} ms입니다(p99). "
    if left <= 0:
        return text + "시간이 모자라 화면을 놓칩니다. 속도를 낮추거나 모델을 줄여야 합니다."
    text += f"약 {left:.0f} ms가 남아 다른 작업에 쓸 수 있습니다."
    if run["skipped"]:
        text += f" 지금까지 {run['skipped']}장을 놓쳤습니다."
    return text


def explain_state(status):
    """지금 상태를 (수준, 제목, 설명, 할 일)로 바꾼다. 수준은 ok, idle, bad."""
    run = status["run"]
    last = status["history"][-1] if status["history"] else None
    if not status["current"]:
        if last and not last["ok"]:
            meaning, action = explain_reason(last["reason"])
            return "bad", "배포에 실패했고, 되돌아갈 버전이 없습니다", meaning, action
        return "idle", "아직 배포한 버전이 없습니다", "", "최신 커밋을 배포하세요."
    if status["running"]:
        silent = run["silent_seconds"] if run else None
        if silent is None or silent > 3:
            if status["running_seconds"] < STARTING_SECONDS:
                return "idle", "시작하는 중입니다", "", ""
            return "bad", "켜져 있지만 응답이 없습니다", "3초 넘게 새 기록이 없습니다.", "다시 시작하세요. 반복되면 이전 버전으로 되돌리세요."
        return "ok", "정상으로 돌고 있습니다", "", ""
    if last and last["action"] == "stop":
        return "idle", "사람이 멈췄습니다", "", "필요하면 다시 시작하세요."
    if last and not last["ok"]:
        if last["restored"]:
            return "idle", "배포에 실패해 이전 버전으로 돌아왔고, 멈춰 있습니다", "배포하기 전에도 멈춰 있었습니다.", "필요하면 다시 시작하세요."
        meaning, action = explain_reason(last["reason"])
        return "bad", "시작하지 못해 멈춰 있습니다", meaning, action
    if run and not run["same_boot"]:
        return "idle", "보드가 다시 켜져서 멈춰 있습니다", "보드를 켜도 저절로 시작하지 않는 설정입니다.", "다시 시작하세요."
    if run and run["last_event"] == "error":
        meaning, action = explain_reason(run["reason"])
        return "bad", "돌다가 오류로 멈췄습니다", meaning, action
    if run and run["last_event"] == "stop":
        return "idle", "멈춰 있습니다", "정상적으로 끝났습니다.", "필요하면 다시 시작하세요."
    return ("bad", "갑자기 꺼졌습니다",
            f"마지막 기록 없이 끝났습니다. 강제로 종료됐거나 메모리가 부족했을 수 있습니다. (systemd: {status['result']})",
            "다시 시작하세요. 반복되면 이전 버전으로 되돌리세요.")
