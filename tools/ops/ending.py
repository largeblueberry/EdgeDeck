"""비정상으로 멈춘 실행의 마지막 1분: 그래프에 그릴 값과, 수만 줄에서 고른 근거 몇 줄.

고르는 기준은 셋이다. 평소 모습 한 줄, 평소와 달라진 때, 마지막에 남은 것. 줄인 줄 수는 세어서 함께 알린다.
결정적인 근거(level이 key)는 많아야 한 줄이다. 여러 줄을 강조하면 볼 곳을 알 수 없다.
"""
import json
from statistics import median

from explain import LOW_MEMORY_MB, explain_reason, heat_limit

SECONDS = 60
MEMORY_DROP_MB = 300  # 평소보다 이만큼 넘게 줄면 알린다. analyze.py와 같다
CLOCK_CHANGE = 0.10
NEAR_MISSES = 5  # 초. 이보다 가까이 놓친 장면은 한 줄로 합친다
MAX_MISS_LINES = 3

# (시스템 로그에 들어 있는 글자, 쉬운 문장). 앞에 있을수록 멈춘 이유에 가깝다. explain_run이 판단하는 순서와 같다
DECISIVE = [
    ("OOM killer", "메모리가 부족해 시스템이 프로그램을 강제로 껐습니다"),
    ("oom-kill", "메모리가 부족해 시스템이 프로그램을 강제로 껐습니다"),
    ("timed out. Killing", "멈추라는 요청에 답이 없어 시스템이 강제로 껐습니다"),
    ("9/KILL", "강제 종료 신호(KILL)를 받고 끝났습니다"),
    ("/SEGV", "잘못된 메모리를 건드려 프로그램이 깨졌습니다(SEGV)"),
    ("/ABRT", "프로그램이 스스로 비정상 종료했습니다(ABRT)"),
    ("/BUS", "메모리를 읽지 못해 프로그램이 깨졌습니다(BUS)"),
    ("/ILL", "이 칩이 모르는 명령을 실행해 프로그램이 깨졌습니다(ILL)"),
]


def describe_ending(run, report, events):
    """events는 analyze를 거쳐 t(시작한 뒤 지난 초)가 있는 것. run은 보드의 요약과 멈춘 이유."""
    zero = next(event for event in events if event["event"] == "start")["mono"]
    system = [{"t": item["mono"] - zero, "text": item["text"]} for item in run["system_log"]]
    end = max([events[-1]["t"], *(item["t"] for item in system)])
    begin = max(0, end - SECONDS)
    alive = [event for event in events if event["event"] == "alive"]
    lines = [*board_lines(alive, begin), *miss_lines(report["misses"], begin), *last_lines(events[-1]), *system_lines(system)]
    if not run["same_boot"] and run["boot_ended_cleanly"] is False:
        lines.append(line(end, "보드", "보드의 기록도 종료했다는 말 없이 여기서 끊겼습니다", level="key"))
    lines.sort(key=lambda item: item["t"])
    keep_one_key(lines)
    count_hidden(lines, events)
    for item in lines:
        item["ts"] = report["started_ts"] + item.pop("t")
    return {"seconds": round(end - begin), "points": make_points(events, begin, end), "lines": lines, "total": len(events) + len(system),
            "limits": {"mem_free_mb": LOW_MEMORY_MB, "temp_c": heat_limit(any("gpu_mhz" in event for event in alive))[0],
                       "slow": report["budget_ms"]}}


def line(t, who, text, raw="", level=""):
    """level: key는 결정적인 근거, dim은 배경, 빈 글자는 보통."""
    return {"t": t, "who": who, "text": text, "raw": raw, "level": level}


def raw_text(event):
    """기록 파일에 있던 모양. 실행마다 같은 칸은 뺀다."""
    return json.dumps({key: value for key, value in event.items() if key not in ("host", "boot", "run", "node", "t")}, ensure_ascii=False)


def gigabytes(megabytes):
    return f"{megabytes / 1024:.1f} GB"


def board_state(event):
    parts = [("mem_free_mb", lambda value: f"남은 메모리 {gigabytes(value)}"), ("temp_c", lambda value: f"온도 {value:.0f} °C"),
             ("gpu_mhz", lambda value: f"GPU {value} MHz")]
    return ", ".join(show(event[key]) for key, show in parts if key in event)


def board_lines(alive, begin):
    """마지막 1분의 처음 상태, 평소와 달라진 때, 마지막 상태."""
    inside = [event for event in alive if event["t"] >= begin]
    if not inside or not board_state(inside[0]):
        return []
    before = [event for event in alive if begin - SECONDS <= event["t"] < begin] or inside[:1]

    def usual(key):
        values = [event[key] for event in before if key in event]
        return median(values) if values else None

    def since(changed):
        """달라진 뒤 끝까지 돌아오지 않은 첫 때. 잠깐 튄 것은 이유가 아니다."""
        found = None
        for event in reversed(inside):
            if not changed(event):
                break
            found = event
        return found

    found = {}  # 한 기록에서 두 가지가 달라졌으면 한 줄로 합친다

    def add(event, text):
        if event:
            found.setdefault(event["t"], (event, []))[1].append(text(event))

    memory, clock, (hot, _) = usual("mem_free_mb"), usual("gpu_mhz"), heat_limit(any("gpu_mhz" in event for event in alive))
    if memory:
        add(since(lambda event: memory - event.get("mem_free_mb", memory) > MEMORY_DROP_MB),
            lambda event: f"남은 메모리가 줄기 시작했습니다: {gigabytes(memory)} → {gigabytes(event['mem_free_mb'])}")
        if memory >= LOW_MEMORY_MB:
            add(since(lambda event: event.get("mem_free_mb", memory) < LOW_MEMORY_MB),
                lambda event: f"남은 메모리가 {LOW_MEMORY_MB} MB 아래로 내려갔습니다")
    if clock:
        add(since(lambda event: abs(event.get("gpu_mhz", clock) / clock - 1) > CLOCK_CHANGE),
            lambda event: f"GPU 클럭이 바뀌었습니다: {clock:.0f} → {event['gpu_mhz']} MHz")
    add(since(lambda event: event.get("temp_c", 0) >= hot), lambda event: f"온도가 {hot} °C를 넘었습니다")

    first, last = inside[0], inside[-1]
    lines = [line(event["t"], "보드", ", ".join(texts), raw_text(event)) for event, texts in found.values()]
    if first["t"] not in found:
        lines.append(line(first["t"], "보드", board_state(first), raw_text(first), "dim"))
    if last["t"] not in found and last is not first:
        lines.append(line(last["t"], "보드", "마지막으로 남긴 상태: " + board_state(last), raw_text(last)))
    return lines


def miss_lines(misses, begin):
    groups = []
    for miss in misses:
        if miss["t"] < begin:
            continue
        if groups and miss["t"] - groups[-1]["last"] <= NEAR_MISSES:
            groups[-1]["count"] += miss["count"]
            groups[-1]["last"] = miss["t"]
        else:
            groups.append({"t": miss["t"], "last": miss["t"], "count": miss["count"]})
    return [line(group["t"], "프로그램", f"장면 {group['count']}장을 놓쳤습니다") for group in groups[-MAX_MISS_LINES:]]


def last_lines(event):
    if event["event"] == "error":
        return [line(event["t"], "프로그램", "오류를 남기고 끝났습니다: " + explain_reason(event["reason"])[0], event["reason"], "key")]
    if event["event"] == "stop":
        return [line(event["t"], "프로그램", "멈추라는 요청을 받고 끝냈습니다", raw_text(event))]
    return [line(event["t"], "프로그램", "여기서 프로그램의 기록이 끊겼습니다", raw_text(event))]


def system_lines(system):
    """아는 말은 쉬운 문장으로 바꾸고, 모르는 말은 원문 그대로 둔다."""
    lines, best = [], min((rank(item["text"]) for item in system), default=len(DECISIVE))
    for item in system:
        order = rank(item["text"])
        if order < len(DECISIVE):
            text, level = DECISIVE[order][1], "key" if order == best else "dim"
        elif "Failed with result" in item["text"]:
            text, level = "시스템이 이 실행을 실패로 적었습니다", "dim"
        else:
            text, level = item["text"], "dim"
        if not any(other["text"] == text for other in lines):  # 같은 뜻이 되풀이되면 처음 것만
            lines.append(line(item["t"], "시스템", text, item["text"], level))
    return lines


def rank(text):
    return next((order for order, (words, _) in enumerate(DECISIVE) if words in text), len(DECISIVE))


def keep_one_key(lines):
    """프로그램이 남긴 오류가 있으면 그것이 이유다. 뒤따른 시스템의 말은 결과다."""
    keys = [item for item in lines if item["level"] == "key"]
    chosen = next((item for item in keys if item["who"] == "프로그램"), keys[0] if keys else None)
    for item in keys:
        if item is not chosen:
            item["level"] = ""


def count_hidden(lines, events):
    """줄마다 바로 앞 줄과의 사이에서 뺀 기록의 수."""
    for before, item in zip([None, *lines], lines):
        item["hidden"] = sum(before["t"] < event["t"] < item["t"] for event in events) if before else 0


def make_points(events, begin, end):
    """1초마다 한 점. t는 멈춘 때가 0이고 그 앞은 음수다."""
    points, slow = [], []
    for event in events:
        if event["t"] < begin:
            continue
        if event["event"] == "frame":
            slow.append(event["latency_ms"])
        elif event["event"] == "alive":
            points.append({"t": round(event["t"] - end, 2), "slow": max(slow, default=None),
                           **{key: event[key] for key in ("mem_free_mb", "temp_c") if key in event}})
            slow = []
    return points
