"""고른 결과를 붙여 넣을 글로 만든다. 잰 사실만 적는다. 비교, 해석, 추천은 적지 않는다.

결과 하나를 사실 목록(facts)으로 한 번만 만들고, 글(as_text)과 표(as_markdown)는 그것을 옮겨 적기만 한다.
그래서 두 복사의 내용이 어긋나지 않는다. 보드 주소와 계정은 결과 파일에 없어서 들어가지 않는다.
"""
STEP = 30  # 흐름은 bench.to_timeline이 줄인 30초 구간으로 본다


def facts(result):
    """(항목, 값) 목록. 없는 항목은 넣지 않는다. 속도 제한은 못 쟀어도 '안 잼'으로 늘 넣는다."""
    found = [
        ("보드", result["board"]),
        ("모델", result["model"]),
        ("조건", ", ".join([result["setting"], result["length"], *([result["mode"]] if result["mode"] != "-" else [])])),
        ("평균", unit(result["mean"], "ms")),
        ("p99", unit(result["p99"], "ms")),
        ("최대", unit(result["max"], "ms")),
        ("처리", unit(result["fps"], "FPS")),
    ]
    if result["paced"]:
        found.append(("놓침", unit(result["skipped"], "장", "")))
    found.append(("클럭", f"{result['chip']} {unit(result['clock'], 'MHz')}"))
    if result["chip"] == "GPU":  # 라즈베리파이는 전력을 잴 수 없다
        found.append(("전력", unit(result["power"], "W")))
    found += [("온도", f"{result['temp']} °C"), ("속도 제한", result["slowed"])]
    if moved := flow(result):
        found.append(("흐름", moved))
    if result["busy_before"]:
        found.append(("재기 전 다른 프로그램", f"CPU {result['busy_before']}%"))
    return [*found, ("잰 때", result["date"])]


def unit(value, name, space=" "):
    return value if value == "안 잼" else f"{value}{space}{name}"


def flow(result):
    """1분 이상 쟀을 때 처음과 마지막 30초의 평균 지연. 끝에 남은 짧은 구간은 쓰지 않는다."""
    rows = [row for row in result["timeline"] if row["from_s"] + STEP <= result["seconds_number"]]
    if len(rows) < 2:
        return ""
    return f"처음 {STEP}초 {rows[0]['mean_ms']:.2f} ms → 마지막 {STEP}초 {rows[-1]['mean_ms']:.2f} ms"


def as_text(results):
    """기호 없는 글. 메신저처럼 Markdown을 그리지 않는 곳에서도 그대로 읽힌다."""
    blocks = [f"추론 속도 측정 {len(results)}건"]
    for number, result in enumerate(results, 1):
        has = dict(facts(result))
        board = [has["클럭"], *([f"전력 {has['전력']}"] if "전력" in has else []), f"온도 {has['온도']}", f"속도 제한 {has['속도 제한']}"]
        lines = [
            f"{number}. {has['보드']} / {has['모델']}",
            f"- 조건: {has['조건']} ({has['잰 때']})",
            f"- 지연: 평균 {has['평균']}, p99 {has['p99']}, 최대 {has['최대']}",
            f"- 처리: {has['처리']}" + (f", 놓침 {has['놓침']}" if "놓침" in has else ""),
            f"- 보드: {', '.join(board)}",
        ]
        if "흐름" in has:
            lines.append(f"- 흐름: {has['흐름']}")
        if "재기 전 다른 프로그램" in has:
            lines.append(f"- 재기 전: 다른 프로그램이 {has['재기 전 다른 프로그램']} 사용")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


DELAY = ("평균", "p99", "최대")
ROWS = ("보드", "모델", "조건", " / ".join(DELAY), "처리", "놓침", "클럭", "전력", "온도", "속도 제한", "흐름", "재기 전 다른 프로그램", "잰 때")


def as_markdown(results):
    """항목이 아래로, 결과가 옆으로 가는 표. 같은 줄에서 숫자를 나란히 볼 수 있다. 아무 결과에도 없는 항목은 뺀다."""
    columns = [dict(facts(result)) for result in results]
    for column in columns:
        values = [column.pop(name) for name in DELAY]
        together = " / ".join(values)
        if all(value.endswith(" ms") for value in values):  # 안 잰 값이 섞이면 단위를 각각 둔다. '안 잼 ms'가 되지 않게
            together = together.replace(" ms", "") + " ms"
        column[" / ".join(DELAY)] = together
    rows = [["", *(str(number) for number in range(1, len(columns) + 1))], ["---"] * (len(columns) + 1)]
    rows += [[name, *(column.get(name, "-") for column in columns)] for name in ROWS if any(name in column for column in columns)]
    table = "\n".join("| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows)
    return f"### 추론 속도 측정 {len(results)}건\n\n{table}\n"
