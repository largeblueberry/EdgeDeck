"""보드의 상태를 "무슨 일이고, 그래서 무엇을 하면 되나"로 바꾼다. 화면과 명령이 같은 문장을 쓴다.

기록을 근거로 보여 줄 수 있는 것만 말한다. 이유가 기록에 없으면 없다고 하고 짐작하지 않는다.
"""

# (이유에 들어 있는 글자, 쉬운 설명, 할 일). 위에서부터 처음 맞는 것을 쓴다
KNOWN_REASONS = [
    ("엔진이 없음", "보드에 모델 엔진 파일이 없습니다.", "엔진을 ~/robot/shared/models에 넣은 뒤 다시 배포하세요."),
    ("엔진을 읽지 못함", "모델 엔진 파일을 읽지 못했습니다.", "엔진을 이 보드에서 다시 만드세요."),
    ("CUDA 오류", "GPU 작업이 실패했습니다.", "다시 시작하세요. 반복되면 이전 버전으로 되돌리세요."),
    ("SyntaxError", "코드에 문법 오류가 있습니다.", "이 커밋의 코드를 고쳐 새로 커밋하세요."),
    ("ModuleNotFoundError", "필요한 파일이나 패키지가 없습니다.", "원문에 나온 이름이 이 커밋에 있는지 확인하세요."),
    ("ImportError", "필요한 파일이나 패키지를 불러오지 못했습니다.", "이 커밋의 import를 확인하세요."),
    ("정상 신호", "켜졌지만 제때 일을 시작하지 못했습니다.", "이 커밋에서 시작할 때 오래 걸리는 부분을 확인하세요."),
]
RESTART = "다시 시작하세요. 반복되면 이전 버전으로 되돌리세요."

ACTION_NAMES = {"deploy": "배포", "rollback": "되돌리기", "start": "다시 시작", "stop": "멈춤", "mode": "전원 모드 변경"}

STARTING_SECONDS = 10  # 켠 지 이만큼 안 됐으면 기록이 없어도 고장이 아니다. board_side의 CHECK_SECONDS와 같다
MIN_SAMPLES = 300  # 이보다 적으면 p99가 한두 번의 느린 추론에 휘둘린다
LOW_MEMORY_MB = 500  # 우리가 정한 값. 이보다 적게 남으면 강제 종료될 수 있다
SLOWER = 1.10  # 이전 버전보다 10% 넘게 느리면 알린다. 같은 버전도 잴 때마다 몇 %는 다르다
SAME_CLOCK = 0.10  # GPU 클럭이 이만큼 넘게 다르면 속도를 비교하지 않는다. 한가할수록 클럭이 내려가 느려진다
ACTION_SECONDS = 40  # 배포는 확인까지 마친 뒤 기록된다. 멈춘 때와 이만큼까지 벌어질 수 있다


def heat_limit(jetson):
    """(이 온도부터 알린다, 칩이 스스로 느려지는 온도). 근거는 docs/07의 S5와 S11."""
    return (90, "99 °C가 되면 칩이 스스로 느려집니다.") if jetson else (75, "라즈베리파이는 80 °C부터 칩이 스스로 느려집니다.")


def explain_now(infos, checks, jetson):
    """메모리, 온도, 저장 공간을 "얼마나 남았고 괜찮은가"로 바꾼다. 기준은 도는 중에 보는 것(explain_health)과 같다. 읽지 못한 것은 뺀다."""
    found, result = {info["name"]: info for info in infos}, []
    disk_ok = next((check["ok"] for check in checks if check["name"] == "저장 공간"), True)
    for name in ("메모리", "저장 공간"):
        info = found.get(name, {})
        if not info.get("total_gb"):
            continue
        used, total = info["used_gb"], info["total_gb"]
        ok = (total - used) * 1024 >= LOW_MEMORY_MB if name == "메모리" else disk_ok
        digits = 1 if total < 10 else 0
        result.append({"name": name, "ok": ok, "value": f"{total - used:.{digits}f} GB 남음", "meter": min(1, used / total),
                       "meaning": ("" if ok else "거의 다 썼습니다. ") + f"전체 {total:.{digits}f} GB 중 {used:.{digits}f} GB 사용"})
    celsius = found.get("온도", {}).get("celsius")
    if celsius is not None:
        ok, slow = celsius < heat_limit(jetson)[0], 99 if jetson else 80
        result.append({"name": "온도", "ok": ok, "value": f"{celsius:.0f} °C", "meter": min(1, celsius / slow),
                       "meaning": ("정상입니다." if ok else "뜨겁습니다. 식히거나 하던 일을 줄이세요.") + f" {slow} °C가 되면 보드가 스스로 느려집니다."})
    return result


def explain_reason(reason):
    """(쉬운 설명, 할 일). 모르는 이유는 아는 척하지 않는다."""
    for text, meaning, action in KNOWN_REASONS:
        if text in (reason or ""):
            return meaning, action
    return "처음 보는 오류입니다.", "원문을 이 커밋을 만든 사람에게 보여 주세요."


# --- 왜 멈췄나 ---

def action_that_ended(run, history):
    """이 실행이 끝난 바로 뒤에 기록된 동작. 시각만 보지 않고 버전도 맞아야 한다."""
    if not run["release"]:
        return None
    near = [(entry["ts"] - run["last_ts"], entry) for entry in history if run["release"] in (entry["before"], entry["commit"])]
    near = [(gap, entry) for gap, entry in near if -1 <= gap <= ACTION_SECONDS]
    # 멈춘 뒤에 기록된 것이 먼저다. 시작하자마자 멈추면 이 실행을 시작한 동작도 1초 안에 있다
    return min(near, key=lambda item: (item[0] < -0.1, abs(item[0])), default=(None, None))[1]


def explain_run(run, history):
    """끝난 실행 하나가 왜 멈췄는지 설명한다."""
    lines = run["system_lines"]
    system = " ".join(lines)

    def result(level, title, why, todo="", evidence=lines):
        return {"level": level, "title": title, "why": why, "todo": todo, "evidence": evidence}

    if run["last_event"] == "error":
        meaning, todo = explain_reason(run["reason"])
        return result("bad", "오류로 멈췄습니다", meaning, todo, evidence=[run["reason"], *lines])

    action = action_that_ended(run, history)
    if action and not action["ok"] and action["commit"] == run["release"]:
        meaning, todo = explain_reason(action["reason"])
        return result("bad", "정상으로 켜지지 않아 멈췄습니다", meaning, todo, evidence=[action["reason"], *lines])

    if run["last_event"] == "stop":
        if action:
            title = {"stop": "정상 종료되었습니다", "start": "다시 시작하려고 멈췄습니다", "deploy": "새 버전을 배포하려고 멈췄습니다",
                     "rollback": "이전 버전으로 되돌리려고 멈췄습니다", "mode": "전원 모드를 바꾸려고 멈췄습니다"}[action["action"]]
            return result("idle", title, "정상적으로 끝났습니다.", evidence=[f"이 앱의 기록: {ACTION_NAMES[action['action']]} {action['commit'].split('-', 1)[0][:7]}"])
        if not run["same_boot"] and run["boot_ended_cleanly"]:
            return result("idle", "보드를 끄거나 다시 켜서 멈췄습니다", "프로그램은 정상적으로 끝났습니다. 보드를 켜도 저절로 시작하지 않는 설정입니다.",
                          "다시 시작하세요.")
        return result("idle", "이 앱이 아닌 곳에서 멈췄습니다", "멈추라는 요청을 받고 정상적으로 끝났습니다. 누가 멈췄는지는 기록에 없습니다.")

    # 여기부터는 마지막 기록을 남기지 못하고 끝난 경우다
    if "OOM killer" in system or "oom-kill" in system:
        return result("bad", "메모리가 부족해 강제로 꺼졌습니다", "보드의 메모리가 모자라 시스템이 이 프로그램을 껐습니다.",
                      "함께 도는 프로그램을 줄이거나 더 작은 모델을 쓰세요.")
    if "timed out. Killing" in system:
        return result("bad", "멈추라는 요청에 답하지 않아 강제로 꺼졌습니다", "10초 안에 스스로 끝나지 않았습니다.",
                      "이 커밋에서 오래 걸리거나 멈춰 있는 부분을 확인하세요.")
    if "9/KILL" in system:
        who = "누군가 명령으로 껐습니다." if "on client request" in system else "누가 껐는지는 기록에 없습니다."
        return result("bad", "강제로 꺼졌습니다", f"프로그램이 스스로 끝난 것이 아닙니다. {who}", RESTART)
    if any(signal in system for signal in ("/SEGV", "/ABRT", "/BUS", "/ILL")):
        return result("bad", "프로그램이 깨져서 꺼졌습니다", "Python 오류가 아니라 시스템 신호로 끝났습니다. 어디서 났는지는 기록에 없습니다.", RESTART)
    if not run["same_boot"] and run["boot_ended_cleanly"] is False:
        return power_cut(run, result)
    return result("bad", "갑자기 꺼졌습니다", "이유는 기록에 없습니다.", RESTART)


def power_cut(run, result):
    """프로그램과 보드의 기록이 함께 끊긴 경우. 플러그를 뽑은 것과 잭이 빠진 것은 기록으로 구분되지 않는다.

    일부러 뽑은 날도 있어서 고장(bad)으로 표시하지 않는다. 되돌리기는 권하지 않는다. 전원 문제는 버전과 상관없다.
    """
    temp, memory = run.get("temp_c"), run.get("mem_free_mb")
    limit = heat_limit(run.get("gpu_mhz") is not None)[0]
    evidence = []
    if temp is not None:
        evidence.append(f"꺼지기 직전 약 45초의 최고 온도: {temp:.0f} °C ({limit} °C부터 주의)")
    if memory is not None:
        evidence.append(f"꺼지기 직전 약 45초의 최소 남은 메모리: {memory / 1024:.1f} GB ({LOW_MEMORY_MB} MB 아래면 위험)")
    why = "플러그를 뽑았거나 전원 잭이 빠진 것으로 보입니다. 프로그램과 보드의 기록이 함께 끊겼습니다."
    if temp is not None and memory is not None:
        if temp < limit and memory >= LOW_MEMORY_MB:
            why += " 과열이나 메모리 부족은 아니었습니다."
        else:
            why += " 다만 꺼지기 직전 " + ("온도가 높았습니다." if temp >= limit else "메모리가 거의 없었습니다.")
    todo = "일부러 뽑은 게 아니면 전원 잭과 어댑터를 확인하세요. 뽑기 전에 보드를 먼저 종료하면 정상 종료로 기록됩니다."
    return result("idle", "전원이 끊겨 꺼졌습니다", why, todo, evidence=evidence)


# --- 지금 잘 돌고 있나 ---

def explain_health(run, older=(), jetson=True):
    """(이름, 정상 여부, 값, 뜻, 막대로 그릴 비율) 목록. 정상 여부가 None이면 아직 모르는 것이다. older는 이전 실행들, 새것부터."""
    checks = []

    def add(name, ok, value, meaning="", meter=None):
        checks.append({"name": name, "ok": ok, "value": value, "meaning": meaning, "meter": meter})

    if not run["fps"]:  # 목표 속도를 적지 않은 프로그램은 추론이 아니다. 센서 수집이나 서버의 속도는 판단할 수 없다
        add("신호", True, "정상", "최근 3초 안에 기록이 왔습니다.")
    elif run["samples"] < MIN_SAMPLES:
        add("속도", None, f"재는 중입니다 ({run['samples']}/{MIN_SAMPLES}장)")
    else:
        missed, window = run["recent_skipped"], f"최근 {run['window_seconds']:.0f}초 동안"
        earlier = run["skipped_after_warmup"] - missed
        before = f" 그 전에는 {earlier}장을 놓쳤습니다. 언제였는지는 실행 기록에서 볼 수 있습니다." if earlier > 0 else ""
        add("속도", not missed, f"초당 {run['fps_actual']:.1f}장 (목표 {run['fps']:g}장)",
            (f"{window} {missed}장을 놓쳤습니다." if missed else f"{window} 놓친 장면이 없습니다.") + before)
        budget = 1000 / run["fps"]
        left = budget - run["p99_ms"]
        add("여유", left > 0, f"한 장에 {budget:.0f} ms 중 {run['p99_ms']:.0f} ms 사용",
            f"약 {left:.0f} ms를 다른 작업에 쓸 수 있습니다. 느릴 때(p99) 기준입니다." if left > 0
            else "시간이 모자랍니다. 속도를 낮추거나 모델을 줄여야 합니다.", meter=min(1, run["p99_ms"] / budget))
    if run["temp_c"] is not None:
        hot, limit = heat_limit(jetson)
        cool = run["temp_c"] < hot
        add("온도", cool, f"{run['temp_c']:.0f} °C", limit + ("" if cool else " 식히거나 부하를 줄이세요."))
    if run["mem_free_mb"] is not None:
        enough = run["mem_free_mb"] >= LOW_MEMORY_MB
        add("메모리", enough, f"{run['mem_free_mb'] / 1024:.1f} GB 남음",
            "" if enough else "더 줄면 시스템이 프로그램을 강제로 끌 수 있습니다.")
    previous = next((other["release"] for other in older if other["release"] not in (None, run["release"])), None)
    if previous and run["fps"] and run["samples"] >= MIN_SAMPLES:
        name = f"이전 버전({previous.split('-', 1)[0][:7]})과 비교"
        best = fastest_comparable(run, [other for other in older if other["release"] == previous], jetson)
        if not best:
            add(name, None, "비교할 수 없음", "속도, 전원 모드, GPU 클럭이 같은 실행 기록이 없습니다.")
        else:
            ratio = run["mean_ms"] / best["mean_ms"]
            value = f"평균 {best['mean_ms']:.1f} → {run['mean_ms']:.1f} ms"
            if ratio > SLOWER:
                add(name, False, value, f"{(ratio - 1) * 100:.0f}% 느려졌습니다.")
            else:
                add(name, True, value, "비슷합니다." if ratio > 2 - SLOWER else f"{(1 - ratio) * 100:.0f}% 빨라졌습니다.")
    return checks


def fastest_comparable(run, others, jetson):
    """조건이 같은 실행 중 가장 빠른 것. 다른 프로그램의 방해는 시간을 늘리기만 하므로 가장 빠른 것이 제 속도에 가깝다."""
    comparable = [other for other in others if other["samples"] >= MIN_SAMPLES
                  and (other["fps"], other["power_mode"]) == (run["fps"], run["power_mode"])
                  and (not jetson or same_clock(run["gpu_mhz"], other["gpu_mhz"]))]
    return min(comparable, key=lambda other: other["mean_ms"], default=None)


def same_clock(one, other):
    return bool(one and other) and abs(other / one - 1) <= SAME_CLOCK


def explain_state(status):
    """지금 상태 한 장. 수준은 ok, idle, bad."""
    runs, history = status["runs"], status["history"]
    run = runs[0] if runs else None
    # 멈춰 있을 때 모드만 바꾼 기록은 건너뛴다. 그 앞의 실패가 가려지면 안 된다
    last = next((entry for entry in reversed(history) if entry["commit"] or entry["action"] != "mode"), None)

    def result(level, title, detail="", action="", health=()):
        return {"level": level, "title": title, "detail": detail, "action": action, "health": list(health)}

    if not status["current"]:
        if last and not last["ok"]:
            return result("bad", "배포에 실패했고, 되돌아갈 버전이 없습니다", *explain_reason(last["reason"]))
        return result("idle", "아직 배포한 버전이 없습니다", "", "최신 커밋을 배포하세요.")
    if status["running"]:
        if status.get("unreadable"):  # 이전 실행을 지금 실행으로 착각하지 않게 먼저 본다
            return result("bad", "돌고 있지만 기록을 읽을 수 없습니다", f"기록의 형식이 다릅니다. 원문: {status['unreadable']}",
                          "기록을 event_log.py로 남기는지 확인하세요. 멈추기와 되돌리기는 쓸 수 있습니다.")
        silent = run["silent_seconds"] if run else None
        if silent is None or silent > 3 or run["last_event"] in ("stop", "error"):
            if status["running_seconds"] < STARTING_SECONDS:
                return result("idle", "시작하는 중입니다")
            return result("bad", "켜져 있지만 응답이 없습니다", "3초 넘게 새 기록이 없습니다.", RESTART)
        health = explain_health(run, runs[1:], status["jetson"])
        if any(check["ok"] is False for check in health):
            return result("bad", "돌고 있지만 확인할 것이 있습니다", health=health)
        return result("ok", "정상으로 돌고 있습니다", health=health)
    if last and not last["ok"]:
        if last["restored"]:
            if last["action"] == "rollback":
                return result("idle", "되돌리기에 실패해 원래 버전으로 돌아왔고, 멈춰 있습니다", "되돌리기 전에도 멈춰 있었습니다.", "필요하면 다시 시작하세요.")
            return result("idle", "배포에 실패해 이전 버전으로 돌아왔고, 멈춰 있습니다", "배포하기 전에도 멈춰 있었습니다.", "필요하면 다시 시작하세요.")
        return result("bad", "시작하지 못해 멈춰 있습니다", *explain_reason(last["reason"]))
    if status.get("unreadable"):  # runs[0]은 그 이전 실행이다. 그 실행이 끝난 이유를 지금 멈춘 이유로 보여 주지 않는다
        pressed = last and last["action"] == "stop"
        return result("idle" if pressed else "bad", "멈춰 있고, 마지막 기록을 읽을 수 없습니다", f"왜 멈췄는지 알 수 없습니다. 원문: {status['unreadable']}",
                      "기록을 event_log.py로 남기는지 확인하세요.")
    if not run:
        return result("idle", "멈춰 있습니다", "", "필요하면 다시 시작하세요.")
    ended = explain_run(run, history)
    return result(ended["level"], ended["title"], ended["why"], ended["todo"] or "필요하면 다시 시작하세요.")
