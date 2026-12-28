#!/usr/bin/env python3
"""보드 안에서 도는 부분. 노트북의 ops.py가 SSH로 보내 실행한다: python3 - <명령> < board_side.py

바꾸기, 확인, 되돌리기를 보드 안에서 한 번에 끝낸다. 도중에 SSH가 끊겨도 어중간한 상태로 남지 않는다.
결과는 JSON 한 줄로 출력한다. 보드에 기본으로 있는 Python만 쓴다.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path.home() / "robot"
RELEASES, LOGS, CURRENT = ROOT / "releases", ROOT / "logs", ROOT / "current"
HISTORY = ROOT / "deploys.jsonl"
DELETIONS = ROOT / "deletions.jsonl"
MODELS = ROOT / "shared/models"
UNIT = "robot-infer.service"
UNIT_FOLDER = Path.home() / ".config/systemd/user"
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")

CHECK_SECONDS = 10  # 이 안에 새 기록이 쌓이지 않으면 실패로 본다
ALIVE_NEEDED = 2
KEEP_RELEASES = 3
SHOW_RUNS = 10
TAIL_BYTES = 256 * 1024  # 30 FPS로 약 45초
HEAD_BYTES = 64 * 1024  # 켠 직후 약 10초
WARMUP_SECONDS = 6  # 켠 직후에 놓친 장면은 이상으로 세지 않는다. analyze.py와 같다
FACTS_VERSION = 3  # 모으는 사실이 바뀌면 올린다. 저장해 둔 것을 버리고 다시 모은다


# --- 판단만 하는 함수: 보드 없이 시험한다 ---

def good_versions(history):
    """정상으로 확인된 버전을 오래된 것부터 돌려준다. 마지막이 지금 버전, 그 앞이 되돌아갈 버전이다.

    사람이 되돌리기로 버린 버전은 뺀다. 되돌리기를 두 번 눌러도 버린 버전으로 다시 가지 않는다.
    """
    versions = []
    for entry in history:
        if not entry["ok"] or entry["action"] in ("stop", "mode"):
            continue
        dropped = {entry["commit"]}
        if entry["action"] == "rollback":
            dropped.add(entry["before"])
        versions = [version for version in versions if version not in dropped] + [entry["commit"]]
    return versions


def judge(events, commit):
    """기록을 보고 (정상 여부, 실패 이유)를 돌려준다. 아직 모르면 (None, None)."""
    started = False
    for event in events:
        if event["event"] in ("error", "stop"):
            return False, event.get("reason") or "이유 없이 끝남"
        if event["event"] == "start":
            if event.get("release") != commit:
                return False, f"다른 버전이 실행됨: {event.get('release')}"
            started = True
    if started and sum(event["event"] == "alive" for event in events) >= ALIVE_NEEDED:
        return True, None
    return None, None


def parse_lines(text):
    """쓰는 도중이라 잘린 줄은 건너뛴다."""
    events = []
    for line in text.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return events


def pick_system_log(text):
    """mono는 부팅한 뒤 지난 초. 프로그램 기록의 mono와 같은 시계라서 시각이 뛰어도 한 줄로 이을 수 있다."""
    lines = [{"mono": int(entry["__MONOTONIC_TIMESTAMP"]) / 1e6, "text": entry.get("MESSAGE")} for entry in parse_lines(text)]
    # 글자가 아닌 것이 섞인 줄은 숫자 목록으로 온다. 프로세스마다 한 줄씩 나오는 것과 CPU 사용량은 이유가 아니다
    return [line for line in lines if isinstance(line["text"], str) and line["text"].startswith(f"{UNIT}:")
            and "Killing process" not in line["text"] and "Consumed" not in line["text"]]


# --- 보드를 읽고 바꾸는 함수 ---

def systemctl(*arguments):
    return subprocess.run(["systemctl", "--user", *arguments], capture_output=True, text=True, timeout=30)


def service_state():
    output = systemctl("show", UNIT, "-p", "ActiveState", "-p", "Result", "-p", "InvocationID",
                       "-p", "ActiveEnterTimestampMonotonic").stdout
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def is_running():
    return service_state().get("ActiveState") in ("active", "activating")


def is_measuring():
    return subprocess.run(["pgrep", "-f", r"[b]ench\.py models/|[b]ench_cpu\.py run"], stdout=subprocess.DEVNULL).returncode == 0


def power_modes():
    """이 보드에 있는 전원 모드 {이름: 번호}. 같은 이름이라도 번호는 보드와 JetPack마다 다르다."""
    try:
        text = Path("/etc/nvpmodel.conf").read_text()
    except OSError:
        return {}
    return {name: int(number) for number, name in re.findall(r"^\s*<\s*POWER_MODEL\s+ID=(\d+)\s+NAME=(\w+)", text, re.M)}


def engine_version(file):
    """엔진을 만든 TensorRT 버전. 파일 앞부분에 적혀 있다. 공개된 형식이 아니라서 모양이 다르면 None."""
    try:
        with open(file, "rb") as opened:
            head = opened.read(28)
    except OSError:
        return None
    return ".".join(map(str, head[24:28])) if len(head) == 28 and head[:4] == b"ftrt" and 5 <= head[24] <= 30 else None


def power_mode():
    if not power_modes():  # Jetson이 아니다
        return None
    output = subprocess.run(["nvpmodel", "-q"], capture_output=True, text=True, timeout=10).stdout
    found = re.search(r"NV Power Mode: (.+)", output)
    return found.group(1).strip() if found else None


def current_version():
    return CURRENT.resolve().name if CURRENT.is_symlink() else None


def read_history():
    return parse_lines(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else []


def deployed_apps(history):
    """정상 배포에 쓴 앱. 커밋마다 마지막 하나만, 오래된 것부터. 기록 전체에서 찾는다.
    화면에 보내는 기록은 최근 20줄이라 멈추기와 시작을 여러 번 하면 새 앱으로 배포한 줄이 밀려난다."""
    apps = {}
    for entry in history:
        if entry["action"] == "deploy" and entry["ok"] and entry.get("app"):
            apps.pop(entry["app"].get("commit"), None)
            apps[entry["app"].get("commit")] = entry["app"]
    return list(apps.values())


def record(action, commit, before, ok, reason=None, restored=None, mode=None, versions=None, app=None):
    """app은 배포한 노트북의 앱 버전({"number", "commit"}). 다른 노트북이 자기 앱이 더 오래됐는지 알 수 있다."""
    entry = {"ts": round(time.time(), 3), "boot": BOOT_ID.read_text().split("-")[0], "action": action, "commit": commit,
             "before": before, "ok": ok, "reason": reason, "restored": restored, "mode": mode}
    if versions:
        entry["versions"] = versions
    if app:
        entry["app"] = app
    with open(HISTORY, "a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())
    return entry


def rollback_target():
    current = current_version()
    for version in reversed(good_versions(read_history())):
        if version != current and (RELEASES / version).is_dir():
            return version
    return None


def point_to(commit):
    """링크를 새로 만들어 한 번에 바꿔치기한다. 링크가 없는 순간이 생기지 않는다."""
    temporary = ROOT / ".current-new"
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(RELEASES / commit)
    os.replace(temporary, CURRENT)
    UNIT_FOLDER.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(RELEASES / commit / "robot" / UNIT, UNIT_FOLDER / UNIT)
    systemctl("daemon-reload")


def last_words():
    """기록을 남기기 전에 죽었을 때, 시스템 로그에서 마지막 말을 찾는다."""
    state = service_state()
    output = subprocess.run(["journalctl", "--no-pager", "-o", "cat", f"_SYSTEMD_INVOCATION_ID={state.get('InvocationID')}"],
                            capture_output=True, text=True, timeout=10).stdout
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else f"기록 없이 끝남 ({state.get('Result', '알 수 없음')})"


def start_and_check(commit):
    """버전을 바꿔 시작하고 정상인지 본다. 정상이면 None, 아니면 이유를 돌려준다."""
    systemctl("stop", UNIT)
    try:
        point_to(commit)
    except OSError as error:
        return f"버전을 바꾸지 못함: {error}"
    systemctl("reset-failed", UNIT)
    LOGS.mkdir(exist_ok=True)
    known = set(LOGS.iterdir())
    started = systemctl("start", UNIT)
    if started.returncode != 0:
        return f"서비스를 시작하지 못함: {started.stderr.strip()}"
    deadline = time.monotonic() + CHECK_SECONDS
    while time.monotonic() < deadline:
        running = is_running()  # 기록보다 먼저 본다. 거꾸로 보면 그 사이에 남긴 마지막 기록을 놓친다
        for folder in set(LOGS.iterdir()) - known:
            file = next(folder.glob("*.jsonl"), None)  # 이름은 프로그램마다 다르다
            ok, reason = judge(parse_lines(file.read_text(encoding="utf-8")), commit) if file else (None, None)
            if ok and not (running and is_running()):  # 기록을 읽는 사이에 꺼졌을 수도 있어 한 번 더 본다
                return last_words()  # 정상 신호는 남겼지만 이미 꺼졌다
            if ok is not None:
                return reason
        if not running:
            return last_words()
        time.sleep(0.2)
    return f"{CHECK_SECONDS}초 안에 정상 신호(alive)가 {ALIVE_NEEDED}번 오지 않음"


def remove_old_releases():
    keep = {current_version(), *good_versions(read_history())[-KEEP_RELEASES:]}
    for folder in RELEASES.iterdir():
        if folder.name not in keep and not folder.name.startswith("."):  # .으로 시작하면 지금 받는 중이다
            shutil.rmtree(folder)


# --- 명령 ---

def activate(action, commit, mode=None, versions=None, app=None):
    if is_measuring():  # 배포, 시작, 되돌리기 모두 여기를 지난다
        raise RuntimeError("성능 측정이 돌고 있어 시작하지 않음. 측정이 끝난 뒤 다시 시도")
    before, was_running = current_version(), is_running()
    if not (RELEASES / commit).is_dir():
        raise RuntimeError(f"보드에 없는 버전: {commit}")
    reason = start_and_check(commit)
    restored = None
    if reason:
        systemctl("stop", UNIT)
        if action in ("deploy", "rollback") and before and before != commit:
            # 누르기 전 상태로 돌린다. 멈춰 있었다면 멈춘 채로 둔다
            if was_running:
                restored = before if start_and_check(before) is None else None
                if not restored:
                    systemctl("stop", UNIT)
            else:
                point_to(before)
                restored = before
        elif before is None:
            CURRENT.unlink(missing_ok=True)
    entry = record(action, commit, before, ok=reason is None, reason=reason, restored=restored, mode=mode, versions=versions, app=app)
    remove_old_releases()
    return entry


def rollback():
    target = rollback_target()
    if not target:
        raise RuntimeError("되돌아갈 이전 버전이 없음")
    return activate("rollback", target)


def start():
    if not current_version():
        raise RuntimeError("배포된 버전이 없음")
    return activate("start", current_version())


def stop():
    systemctl("stop", UNIT)
    return record("stop", current_version(), current_version(), ok=True)


def mode_changed(mode):
    """전원 모드는 비밀번호가 필요해서 이미 바꾼 뒤에 불린다. 돌고 있으면 다시 시작한다.

    프로그램은 켜질 때의 모드만 기록한다. 그대로 두면 한 실행에 두 모드의 속도가 섞여 비교가 틀어진다.
    """
    if is_running():
        return activate("mode", current_version(), mode)
    return record("mode", None, None, ok=True, mode=mode)  # 프로그램과 상관없는 기록이라 버전을 적지 않는다


def _run_summary(target):
    """지우기 직전 실행의 버전과 마지막 사건만 꺼낸다. 파일이 깨져 있어도 삭제를 막지 않는다."""
    release = last_event = reason = None
    for file in sorted(target.glob("*.jsonl")):
        try:
            with open(file, "rb") as opened:
                head = parse_lines(opened.read(HEAD_BYTES).decode("utf-8", errors="ignore"))
                opened.seek(max(0, file.stat().st_size - TAIL_BYTES))
                tail = parse_lines(opened.read().decode("utf-8", errors="ignore"))
        except OSError:
            continue
        if head:
            release = head[0].get("release")
        if tail:
            last_event, reason = tail[-1].get("event"), tail[-1].get("reason")
        if head or tail:
            break
    return release, last_event, reason


def delete_run(run_id, who=""):
    """끝난 실행 하나의 기록 폴더를 지운다. 가장 최근 실행(돌고 있거나 현재 멈춤 상태의 근거)은 지우지 않는다."""
    if not re.fullmatch(r"[0-9a-f-]+", run_id):
        raise RuntimeError("없는 실행 번호입니다.")
    target = LOGS / run_id
    if target.parent != LOGS or target.is_symlink() or not target.is_dir():
        raise RuntimeError("기록을 찾을 수 없습니다. 이미 지워졌을 수 있습니다.")
    running = is_running()
    files = sorted(LOGS.glob("*/*.jsonl"), key=lambda file: file.stat().st_mtime, reverse=True)
    if files and files[0].parent.name == run_id:
        if running:
            raise RuntimeError("지금 돌고 있는 실행 기록은 지울 수 없습니다. 먼저 멈춘 뒤 지워 주세요.")
        raise RuntimeError("가장 최근 실행 기록은 현재 멈춤 상태의 근거라 지울 수 없습니다. 새로 실행한 뒤 지워 주세요.")
    if running:
        active_invocation = service_state().get("InvocationID") or ""
        if active_invocation:
            for file in target.glob("*.jsonl"):
                with open(file, "rb") as opened:
                    head = parse_lines(opened.read(HEAD_BYTES).decode("utf-8", errors="ignore"))
                if head and head[0].get("invocation") == active_invocation:
                    raise RuntimeError("지금 돌고 있는 실행 기록은 지울 수 없습니다. 먼저 멈춘 뒤 지워 주세요.")
    release, last_event, reason = _run_summary(target)
    # 저장 공간이 가득 차서 지우는 경우가 있어 폴더를 먼저 지워 공간을 비운 뒤 감사 기록을 쓴다
    shutil.rmtree(target)
    ip = (os.environ.get("SSH_CONNECTION") or "").split()[:1]
    entry = {"ts": round(time.time(), 3), "boot": BOOT_ID.read_text().split("-")[0], "run": run_id,
             "release": release, "last_event": last_event, "reason": reason,
             "who": str(who or "")[:80], "ip": ip[0] if ip else ""}
    audit_saved = True
    try:
        with open(DELETIONS, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
            file.flush()
            os.fsync(file.fileno())
    except OSError:
        audit_saved = False
    return {"ok": True, "deleted": run_id, "audit_saved": audit_saved}


def keeps_logs():
    """재부팅해도 시스템 로그가 남나. 확인하지 못하면 None. 판단은 board_setup.sh의 keeps_logs와 같다."""
    try:
        shown = subprocess.run(["systemd-analyze", "cat-config", "systemd/journald.conf"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if shown.returncode != 0:
        return None
    storage = re.findall(r"^Storage=(\S*)", shown.stdout, re.M)[-1:] or [""]  # 같은 설정이 여러 번 나오면 마지막 것이 이긴다
    return storage[0] == "persistent" or storage[0] in ("", "auto") and Path("/var/log/journal").is_dir()


def preflight(engine=None):
    """engine은 배포할 프로그램이 쓰는 엔진 파일의 이름. 배포할 수 있는지 판단할 재료. 판단은 노트북의 environment.py가 한다."""
    linger = subprocess.run(["loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value"], capture_output=True, text=True)
    good = next((entry for entry in reversed(read_history()) if entry["action"] == "deploy" and entry["ok"] and entry.get("versions")), None)
    file = engine and MODELS / engine
    found = bool(engine) and file.is_file()
    return {"engine": engine and {"found": found, "path": f"~/robot/shared/models/{engine}", "tensorrt": engine_version(file) if found else None},
            "linger": linger.stdout.strip() == "yes", "keeps_logs": keeps_logs(), "measuring": is_measuring(), "apps": deployed_apps(read_history()),
            "good": good and {"ts": good["ts"], "commit": good["commit"], "versions": good["versions"]},
            "releases": sorted(folder.name for folder in RELEASES.glob("[!.]*"))}


def read_system_log(invocation):
    """이 실행에 대해 systemd가 남긴 줄. 메모리 부족이나 강제 종료는 프로그램이 스스로 기록하지 못한다."""
    if not invocation:
        return []
    return pick_system_log(subprocess.run(
        ["journalctl", "--no-pager", "-o", "json", "--output-fields=MESSAGE", f"USER_INVOCATION_ID={invocation}"],
        capture_output=True, text=True, timeout=10).stdout)


def boot_ended_cleanly(boot):
    """그때 켜져 있던 보드가 정상으로 꺼졌는지. 시스템 로그가 없으면 None."""
    boots = subprocess.run(["journalctl", "--no-pager", "--list-boots"], capture_output=True, text=True, timeout=10).stdout
    found = re.search(rf"\b{boot}[0-9a-f]{{24}}\b", boots)
    if not found:
        return None
    end = subprocess.run(["journalctl", "--no-pager", "-o", "cat", "-n", "200", f"_BOOT_ID={found.group()}"],
                         capture_output=True, text=True, timeout=10).stdout
    return any(text in end for text in ("Reached target System Reboot", "Reached target System Power Off",
                                        "Reached target Reboot", "Reached target Power-Off", "systemd-shutdown", "Journal stopped"))


def collect_facts(file, boot_now):
    """실행 하나의 요약. 파일이 커도 앞부분과 뒤쪽만 읽는다. 전체 분석은 노트북에서 한다(analyze.py)."""
    with open(file, "rb") as opened:
        head = parse_lines(opened.read(HEAD_BYTES).decode("utf-8", errors="ignore"))
        opened.seek(max(0, file.stat().st_size - TAIL_BYTES))
        events = parse_lines(opened.read().decode("utf-8", errors="ignore"))
    if not head or not events:
        return None
    first, last = head[0], events[-1]
    # 추론이 아닌 프로그램은 frame을 남기지 않고, alive에 frames와 skipped가 없을 수 있다
    warmup = [event.get("skipped", 0) for event in head if event["event"] == "alive" and event["mono"] - first["mono"] <= WARMUP_SECONDS]
    frames = [event for event in events if event["event"] == "frame"]
    alive = [event for event in events if event["event"] == "alive"]
    skipped = [event.get("skipped", 0) for event in alive] or [0]
    latencies = sorted(event["latency_ms"] for event in frames if "latency_ms" in event)
    clocks = [event["gpu_mhz"] for event in alive if "gpu_mhz" in event]
    system = read_system_log(first.get("invocation"))
    window = frames[-1]["mono"] - frames[0]["mono"] if len(frames) > 1 else 0
    return {
        "run": last["run"], "release": first.get("release"), "fps": first.get("fps"), "power_mode": first.get("power_mode"),
        "boot": last["boot"], "started_ts": first["ts"], "last_ts": last["ts"], "last_mono": last["mono"],
        "seconds": round(last["mono"] - first["mono"], 1), "last_event": last["event"], "reason": last.get("reason"),
        "frames": alive[-1].get("frames", len(frames)) if alive else len(frames), "skipped": skipped[-1],
        "skipped_after_warmup": skipped[-1] - max(warmup, default=0) if alive else 0,
        # 아래는 모두 마지막 약 45초의 값이다
        "samples": len(latencies), "window_seconds": round(window, 1),
        "fps_actual": round((len(frames) - 1) / window, 2) if window else None,
        "recent_skipped": skipped[-1] - skipped[0],
        "mean_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "p99_ms": latencies[int(len(latencies) * 0.99)] if latencies else None,
        "temp_c": max((event["temp_c"] for event in alive if "temp_c" in event), default=None),
        "mem_free_mb": min((event["mem_free_mb"] for event in alive if "mem_free_mb" in event), default=None),
        "gpu_mhz": round(sum(clocks) / len(clocks)) if clocks else None,
        "system_log": system, "system_lines": [line["text"] for line in system],
        "boot_ended_cleanly": boot_ended_cleanly(last["boot"]) if last["boot"] != boot_now else None,
    }


def read_facts(file, boot_now):
    """끝난 실행은 한 번만 모으고 저장한다. 시스템 로그는 오래되면 지워지고, 매번 읽으면 추론을 방해한다."""
    saved = file.with_name("facts.json")
    try:
        facts = json.loads(saved.read_text(encoding="utf-8"))
        if facts["version"] == FACTS_VERSION:
            return facts
    except (OSError, ValueError, KeyError):
        pass
    facts = collect_facts(file, boot_now)
    if facts and (facts["boot"] != boot_now or time.monotonic() - facts["last_mono"] > 60):
        saved.write_text(json.dumps({**facts, "version": FACTS_VERSION}), encoding="utf-8")
    return facts


def read_runs():
    """(최근 실행들 새것부터, 가장 최근 기록을 읽지 못한 이유 또는 None). 지금 도는 실행은 저장해 둔 것을 쓰지 않도록 따로 다룬다.

    형식이 다른 기록 하나 때문에 상태 전체가 안 열리면 도는 프로그램을 멈출 수도 없다. 읽지 못한 실행만 뺀다.
    """
    boot_now, running = BOOT_ID.read_text().split("-")[0], is_running()
    files = sorted(LOGS.glob("*/*.jsonl"), key=lambda file: file.stat().st_mtime, reverse=True)
    runs, unreadable = [], None
    for index, file in enumerate(files[:SHOW_RUNS]):
        try:
            facts = collect_facts(file, boot_now) if running and index == 0 else read_facts(file, boot_now)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            if index == 0:
                unreadable = f"{type(error).__name__}: {error}"
            continue
        if facts:
            facts["same_boot"] = facts["boot"] == boot_now
            facts["silent_seconds"] = round(time.monotonic() - facts["last_mono"], 1) if facts["same_boot"] else None
            runs.append(facts)
    return runs, unreadable


def brief():
    """보드 현황 카드 한 장에 필요한 상태. 끝난 실행은 저장된 facts.json을 읽어 가볍고, 상세와 판정이 완전히 같다."""
    state, running = service_state(), is_running()
    since = int(state.get("ActiveEnterTimestampMonotonic") or 0) / 1e6
    history, (runs, unreadable) = read_history(), read_runs()
    return {"current": current_version(), "running": running,
            "running_seconds": round(time.monotonic() - since, 1) if running else None,
            "jetson": Path("/etc/nv_tegra_release").exists(),
            "runs": runs, "unreadable": unreadable,
            "history": [{key: value for key, value in entry.items() if key != "versions"} for entry in history[-10:]]}


def status():
    state, running = service_state(), is_running()
    since = int(state.get("ActiveEnterTimestampMonotonic") or 0) / 1e6
    (runs, unreadable), history = read_runs(), read_history()
    return {"current": current_version(), "running": running, "power_mode": power_mode(), "power_modes": list(power_modes()), "jetson": Path("/etc/nv_tegra_release").exists(), "result": state.get("Result"),
            "running_seconds": round(time.monotonic() - since, 1) if running else None,
            "rollback_to": rollback_target(), "runs": runs, "unreadable": unreadable,
            "history": [{key: value for key, value in entry.items() if key != "versions"} for entry in history[-20:]],
            "apps": deployed_apps(history)}


def main():
    import fcntl  # 보드(리눅스)에만 있다. 노트북에서 시험할 때 불러오지 않게 여기에 둔다

    command, arguments = sys.argv[1], sys.argv[2:]
    RELEASES.mkdir(parents=True, exist_ok=True)
    try:
        if command in ("status", "preflight", "brief"):
            result = {"status": status, "preflight": preflight, "brief": brief}[command](*arguments)
        else:
            with open(ROOT / ".lock", "w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RuntimeError("보드에서 다른 작업이 진행 중입니다. 잠시 뒤 다시 시도하세요.") from None
                if command == "deploy":
                    commit, versions, *app = arguments  # 앱 버전은 0.1.0부터 보낸다
                    result = activate("deploy", commit, versions=json.loads(versions), app=json.loads(app[0]) if app else None)
                else:
                    result = {"rollback": rollback, "start": start, "stop": stop, "mode": mode_changed,
                              "delete-run": delete_run}[command](*arguments)
    except RuntimeError as error:
        result = {"error": str(error)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
