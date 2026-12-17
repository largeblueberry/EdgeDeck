"""실행 하나의 기록 전체를 사람이 읽을 크기로 줄인다. 노트북에서 돈다. 보드에서 하면 추론을 방해한다.

수만 줄 → 결론 한 줄, 그래프의 점 최대 120개, 눈여겨볼 구간 몇 개.
구간은 이 실행 안에서 앞뒤와 비교해 찾는다. 원인은 짐작하지 않는다. 같은 때 기록된
변화와 기록에 없는 것만 말하고, 해석은 사람과 AI에게 맡긴다(handoff.py).
"""
from datetime import datetime
from statistics import median

WINDOW = 5  # 초. 30 FPS면 150장이라 p99가 가장 느린 한 장에 휘둘리지 않는다
WARMUP = 5  # 초. 켠 직후에는 늘 몇 장을 놓친다. 이상으로 세지 않고 따로 적는다
SHAKY = 1.25  # 한 구간의 느릴 때(p99)가 보통(중앙값)보다 이만큼 크면 흔들린 것이다. 조용할 때는 1.02쯤이다
MERGE = 60  # 초. 이보다 가까운 이상은 한 사건으로 본다
LEVEL = 0.10  # 보통 속도가 이만큼 넘게 바뀌어
LEVEL_WINDOWS = 3  # 이만큼 이어지면 속도 단계가 바뀐 것이다
MIN_FRAMES = 300
MAX_POINTS = 120
POINT_SECONDS = (5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600)
HOT_C = 90
MEMORY_DROP_MB = 300
NEVER_RECORDED = ["다른 프로그램의 GPU 사용", "CPU 사용률", "소비 전력"]  # 로그에 칸이 없는 것


def p99(values):
    ordered = sorted(values)
    return ordered[int(len(ordered) * 0.99)]


def length(seconds):
    if seconds < 60:
        return f"{max(1, round(seconds))}초"
    minutes = round(seconds / 60)
    return f"{minutes}분" if minutes < 60 else f"{minutes // 60}시간 {minutes % 60}분"


def clock_time(ts):
    return f"{datetime.fromtimestamp(ts):%H:%M}"


# --- 찾기: 시각은 모두 시작한 뒤 지난 초(t)다 ---

def find_misses(alive, frames, period):
    """놓친 장면을 1초 단위로 찾는다. slow는 추론이 제한 시간을 넘겨 놓친 것인지."""
    misses, before, index = [], {"t": 0, "skipped": 0}, 0
    for event in alive:
        missed = event["skipped"] - before["skipped"]
        while index < len(frames) and frames[index]["t"] < before["t"]:
            index += 1
        if missed:
            end = index
            while end < len(frames) and frames[end]["t"] <= event["t"]:
                end += 1
            inside = frames[max(0, index - 1):end]
            slowest = max((frame["latency_ms"] for frame in frames[index:end]), default=0)
            gap = max((after["t"] - first["t"] for first, after in zip(inside, inside[1:])), default=0)
            misses.append({"t": event["t"], "count": missed, "slow": slowest > period * 1000,
                           "slowest_ms": round(slowest, 1), "gap_ms": round(gap * 1000)})
        before = event
    return misses


def split_windows(frames, seconds):
    """(시작 초, 그 안의 추론 시간들)"""
    windows = {}
    for frame in frames:
        windows.setdefault(int(frame["t"] // seconds) * seconds, []).append(frame["latency_ms"])
    return sorted(windows.items())


def find_shaky(windows, misses):
    """이상이 있던 때를 모아 가까운 것끼리 합친다. [(시작, 끝)]"""
    marks = [(t, t + WINDOW) for t, values in windows if len(values) >= 100 and p99(values) > SHAKY * median(values)]
    marks += [(miss["t"] - 1, miss["t"]) for miss in misses]
    spans = []
    for start, end in sorted(mark for mark in marks if mark[1] > WARMUP + 1):
        if spans and start - spans[-1][1] <= MERGE:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    return [(start, end) for start, end in spans]


def find_levels(windows, spans):
    """보통 속도가 바뀌어 유지된 때. [(초, 앞의 ms, 뒤의 ms)]"""
    changes, level, waiting = [], None, []
    for t, values in windows:
        if t < WARMUP or any(start - WINDOW < t < end for start, end in spans):
            continue
        now = median(values)
        if level is None:
            level = now
        elif abs(now / level - 1) <= LEVEL:
            waiting = []
        else:
            waiting.append((t, now))
            if len(waiting) == LEVEL_WINDOWS:
                after = median(value for _, value in waiting)
                changes.append((waiting[0][0], level, after))
                level, waiting = after, []
    return changes


# --- 설명하기 ---

def board_at(alive, start, end):
    """그 사이 보드 상태의 중앙값. 기록하지 않은 값은 넣지 않는다."""
    inside = [event for event in alive if start <= event["t"] < end]
    values = {key: [event[key] for event in inside if key in event] for key in ("temp_c", "gpu_mhz", "mem_free_mb")}
    return {key: round(median(found), 1) for key, found in values.items() if found}


def board_change(alive, start, end):
    """그 구간과 바로 앞 1분의 보드 상태 비교. (문장들, 기록이 있었는지)"""
    def usual(key, low, high):
        values = [event[key] for event in alive if key in event and low <= event["t"] <= high]
        return median(values) if values else None

    facts, known = [], any("gpu_mhz" in event or "temp_c" in event for event in alive)
    clock, clock_before = usual("gpu_mhz", start, end), usual("gpu_mhz", start - 60, start - 1)
    if clock and clock_before and abs(clock / clock_before - 1) > 0.10:
        facts.append(f"GPU 클럭이 {clock_before:.0f} → {clock:.0f} MHz로 바뀌었습니다.")
    memory, memory_before = usual("mem_free_mb", start, end), usual("mem_free_mb", start - 60, start - 1)
    if memory and memory_before and memory_before - memory > MEMORY_DROP_MB:
        facts.append(f"남은 메모리가 {(memory_before - memory) / 1024:.1f} GB 줄었습니다.")
    hottest = max((event["temp_c"] for event in alive if "temp_c" in event and start <= event["t"] <= end), default=0)
    if hottest >= HOT_C:
        facts.append(f"온도가 {hottest:.0f} °C까지 올랐습니다. 칩은 99 °C에서 스스로 느려집니다.")
    return facts, known


def explain_why(facts, known):
    if facts:
        return "같은 때 " + " ".join(facts)
    # 기록이 아예 없으면 구간마다 되풀이하지 않고 보고서에 한 번만 적는다 (missing)
    return "온도, 메모리, GPU 클럭은 눈에 띄게 변하지 않았습니다." if known else ""


def describe_span(start, end, misses, frames, alive, period):
    inside = [miss for miss in misses if start <= miss["t"] <= end]
    missed, slow = sum(miss["count"] for miss in inside), sum(miss["count"] for miss in inside if miss["slow"])
    values = [frame["latency_ms"] for frame in frames if start <= frame["t"] <= end]
    detail = f"보통 {median(values):.1f} ms, 느릴 때 {p99(values):.1f} ms, 가장 느린 한 장 {max(values):.1f} ms." if values else ""
    if slow:
        detail += f" {slow}장은 추론이 제한 시간 {period * 1000:.0f} ms를 넘겨서 놓쳤습니다."
    if missed - slow:
        detail += f" {missed - slow}장은 추론은 제한 시간 안에 끝났는데 놓쳤습니다."
    return {"t": start, "end": end, "missed": missed, "level": "bad" if missed else "idle",
            "title": f"{missed}장을 놓쳤습니다" if missed else "놓친 장면은 없지만 속도가 들쭉날쭉했습니다",
            "detail": detail, "why": explain_why(*board_change(alive, start, end))}


def describe_level(t, before, after, alive):
    slower = after > before
    return {"t": t, "end": None, "missed": 0, "level": "idle",
            "title": f"추론이 {'느려' if slower else '빨라'}졌습니다: {before:.1f} → {after:.1f} ms",
            "detail": f"{WINDOW * LEVEL_WINDOWS}초 넘게 이어졌습니다.", "why": explain_why(*board_change(alive, t, t + 30))}


def conclude(seconds, frames, spans, moments, period):
    """(수준, 결론 한 줄, 덧붙일 말)"""
    total = length(seconds)
    if len(frames) < MIN_FRAMES:
        return "idle", f"{total}만 돌아서 판단하기에는 짧습니다", ""
    bad = [moment for moment in moments if moment["missed"]]
    missed = sum(moment["missed"] for moment in bad)
    if median(frame["latency_ms"] for frame in frames) > period * 1000 or missed > len(frames) * 0.2:
        return "bad", f"{total} 내내 목표 속도를 따라가지 못했습니다", ""
    if bad:
        worst = max(bad, key=lambda moment: moment["missed"])
        when = f"{clock_time(worst['ts'])}부터 {length(worst['end'] - worst['t'])} 동안"
        if len(bad) == 1:
            return "bad", f"{total} 중 {when} {missed}장을 놓쳤습니다", ""
        return "bad", f"{total} 중 {len(bad)}번에 걸쳐 {missed}장을 놓쳤습니다", f"가장 심한 때는 {when}입니다."
    if spans:
        return "ok", f"{total} 동안 놓친 장면은 없지만 {len(spans)}번 흔들렸습니다", ""
    return "ok", f"{total} 동안 안정적으로 돌았습니다", ""


def analyze(events):
    """기록 전체를 받아 화면과 보고서에 쓸 것만 돌려준다. 추론을 한 장도 못 했으면 None."""
    start = next((event for event in events if event["event"] == "start"), None)
    if not start or not any(event["event"] == "frame" for event in events):
        return None
    # 보드의 시각은 켠 뒤 크게 뛸 수 있다. 지난 시간으로 재고, 시각은 마지막 기록에 맞춰 거꾸로 셈한다
    zero, last = start["mono"], events[-1]
    zero_ts = last["ts"] - (last["mono"] - zero)
    for event in events:
        event["t"] = event["mono"] - zero
    frames = [event for event in events if event["event"] == "frame"]
    alive = [event for event in events if event["event"] == "alive"]
    period, seconds = 1 / start["fps"], last["mono"] - zero

    misses, windows = find_misses(alive, frames, period), split_windows(frames, WINDOW)
    spans = find_shaky(windows, misses)
    moments = [describe_span(*span, misses, frames, alive, period) for span in spans]
    moments += [describe_level(*change, alive) for change in find_levels(windows, spans)]
    moments.sort(key=lambda moment: moment["t"])
    for moment in moments:
        moment["ts"] = zero_ts + moment["t"]
        moment["end_ts"] = None if moment["end"] is None else zero_ts + moment["end"]

    latencies = [frame["latency_ms"] for frame in frames]
    step = next((size for size in POINT_SECONDS if seconds / size <= MAX_POINTS), POINT_SECONDS[-1])
    level, title, detail = conclude(seconds, frames, spans, moments, period)
    temps, clocks, memory = ([event[key] for event in alive if key in event] for key in ("temp_c", "gpu_mhz", "mem_free_mb"))
    at_start = sum(miss["count"] for miss in misses if miss["t"] <= WARMUP + 1)
    facts = [
        ("처리한 장면", f"{len(frames):,}장"),
        ("놓친 장면", f"{sum(miss['count'] for miss in misses)}장" + (f" (켠 직후 {at_start}장 포함)" if at_start else "")),
        ("한 장에 걸린 시간", f"보통 {median(latencies):.1f} ms, 느릴 때(p99) {p99(latencies):.1f} ms"),
        ("목표", f"초당 {start['fps']:g}장 (한 장에 {period * 1000:.0f} ms)"),
        ("온도", f"{min(temps):.0f} ~ {max(temps):.0f} °C" if temps else "기록하지 않음"),
        ("GPU 클럭", f"{min(clocks)} ~ {max(clocks)} MHz" if clocks else "기록하지 않음"),
        ("남은 메모리 최저", f"{min(memory) / 1024:.1f} GB" if memory else "기록하지 않음"),
        ("전원 모드", start.get("power_mode") or "모름"),
        ("모델", start["engine"]),
    ]
    return {
        "run": start["run"], "release": start.get("release"), "started_ts": zero_ts, "ended_ts": last["ts"], "seconds": seconds,
        "level": level, "title": title, "detail": detail, "moments": moments,
        "missing": [*(name for name, values in (("온도", temps), ("GPU 클럭", clocks), ("남은 메모리", memory)) if not values), *NEVER_RECORDED],
        "facts": facts, "lines": len(events), "budget_ms": period * 1000,
        "misses": misses, "point_seconds": step,
        "points": [{"t": t, "usual": round(median(values), 1), "slow": round(p99(values), 1), **board_at(alive, t, t + step)}
                   for t, values in split_windows(frames, step)],
    }
