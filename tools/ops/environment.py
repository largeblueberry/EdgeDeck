"""보드에 깔린 것이 지금 프로그램을 돌릴 수 있는 상태인지 판단한다.

정해 둔 버전과 같은지가 아니라 두 가지를 본다. 엔진을 만든 TensorRT와 지금 TensorRT가 같은지,
마지막으로 정상 배포한 때와 달라진 것이 있는지. 팀마다 쓰는 버전이 달라도 맞는 기준이다.
"""
REBUILD = "보드에서 엔진을 다시 만들어야 합니다. 방법은 tools/ops/README.md의 '엔진 다시 만들기'에 있습니다."


def plain_fix(fix):
    """할 일을 한 줄 문장으로. 화면은 "$ "로 시작하는 줄을 명령으로 그리지만, 진행 문구와 오류에는 표시가 없어야 한다."""
    return fix.replace("\n$ ", " ").replace("\n", " ")


def check_engine(engine, tensorrt):
    """TensorRT는 다른 버전으로 만든 엔진을 읽지 않는다. 세 번째 자리만 달라도 거절한 사례가 있다(docs/07_SOURCES.md의 S9).

    네 번째 자리까지 봐야 하는지는 확인하지 못했다. 그래서 그것만 다르면 막지 않고 알린다.
    """
    check = {"name": "추론 엔진", "ok": True, "fix": "", "blocks_deploy": False}
    if not engine["found"]:
        return {**check, "ok": False, "value": f"없음: {engine['path']}", "fix": REBUILD, "blocks_deploy": True}
    made = engine["tensorrt"]
    if not made or not tensorrt:
        return {**check, "value": "있음. 만든 TensorRT 버전은 확인하지 못함"}
    if made == tensorrt:
        return {**check, "value": f"TensorRT {made}로 만듦. 지금과 같음"}
    differs = made.split(".")[:3] != tensorrt.split(".")[:3]
    if not differs and tensorrt.count(".") == 2:  # JetPack 5의 패키지는 세 자리만 알려 준다
        return {**check, "value": f"TensorRT {made}로 만듦. 지금 {tensorrt}와 같음 (세 자리까지 비교)"}
    return {**check, "ok": False, "value": f"TensorRT {made}로 만들었는데 지금은 {tensorrt}", "fix": REBUILD, "blocks_deploy": differs}


def check_needs(program, report):
    """프로그램이 필요하다고 적은 것 중 이 보드에 없거나 확인할 줄 모르는 것. Android 매니페스트의 uses-feature와 같다.

    notice는 이 보드에서 사람이 고칠 수 있는 것이 아니라는 뜻이다. 화면은 "확인할 것"으로 세지 않는다.

    Jetson에서 TensorRT가 쓸 수 있는 상태인지는 board_check의 "TensorRT (Python)"이 본다. 여기서 또 말하지 않는다.
    """
    check = {"name": "배포할 프로그램", "ok": False}
    if program.get("broken"):
        return [{**check, "value": program["broken"],
                 "blocks_deploy": True, "notice": True,
                 "fix": "보드 상태 보기와 카메라 점검은 그대로 쓸 수 있습니다. 배포 대상을 다시 설정하세요."}]
    if program.get("not_fetched"):
        return [{**check, "value": "저장소를 아직 받지 않았습니다",
                 "blocks_deploy": True, "notice": True,
                 "fix": "보드 상태 보기와 카메라 점검은 그대로 쓸 수 있습니다. 배포 대상을 다시 확인하거나 저장소를 받은 뒤 배포하세요."}]
    if program.get("missing"):
        branch = program.get("branch") or "main"
        return [{**check, "value": f"{branch} 브랜치에 아직 이 보드용 프로그램({program['missing']})이 없습니다",
                 "blocks_deploy": True, "notice": True,
                 "fix": f"보드 상태 보기와 카메라 점검은 그대로 쓸 수 있습니다. 이 보드용 프로그램이 {branch} 브랜치에 올라오면 배포할 수 있습니다."}]
    if program.get("missing_service"):
        return [{**check, "value": f"실행 파일({program['missing_service']})이 없습니다",
                 "blocks_deploy": True, "notice": True,
                 "fix": "보드 상태 보기와 카메라 점검은 그대로 쓸 수 있습니다. 배포 폴더에 robot-infer.service를 넣은 뒤 배포하세요."}]
    if "tensorrt" in program["needs"] and not report["jetson"]:
        return [{**check, "value": "Jetson용입니다. 이 보드에서는 돌지 않습니다", "blocks_deploy": True, "notice": True,
                 "fix": "보드 상태 보기와 카메라 점검은 그대로 쓸 수 있습니다. 이 보드용 프로그램이 준비되면 배포할 수 있습니다."}]
    unknown = [name for name in program["needs"] if name != "tensorrt"]
    return [{**check, "value": f"{', '.join(unknown)}. 이 도구가 확인할 줄 모르는 이름", "blocks_deploy": False,
             "fix": "보드에 있는지 직접 확인하세요. 잘못 적었다면 program.json을 고치세요."}] if unknown else []


def check_linger(linger):
    return {"name": "연결이 끊겨도 계속 돌기", "ok": linger, "value": "켜짐" if linger else "꺼짐", "blocks_deploy": not linger,
            "prepare": not linger, "fix": "" if linger else "지금은 노트북과 연결이 끊기면 보드 프로그램도 꺼집니다. 보드 환경의 '준비 마치기'를 누르세요."}


def check_logs(kept):
    """prepare는 '준비 마치기'(connect.py)로 고칠 수 있다는 뜻이다. 확인하지 못했으면(None) 말하지 않는다."""
    return [] if kept is None else [{
        "name": "재부팅해도 로그 남기기", "ok": kept, "value": "켜짐" if kept else "꺼짐", "blocks_deploy": False, "prepare": not kept,
        "fix": "" if kept else "지금은 보드가 갑자기 꺼지면 이유를 찾을 수 없습니다. '준비 마치기'를 누르면 로그를 저장 장치에 최대 200 MB까지 남깁니다."}]


def find_changes(good, versions):
    """마지막으로 정상 배포한 때와 달라진 버전. 그때 기록이 없으면 None."""
    if not good:
        return None
    now = {item["name"]: item["value"] for item in versions}
    return [{"name": name, "before": good["versions"].get(name), "after": now.get(name)}
            for name in {**good["versions"], **now}
            # 그때는 읽지 않던 항목이면 바뀐 것인지 알 수 없다
            if name in good["versions"] and name in now and good["versions"][name] != now[name]]


def changes_text(changes):
    return ", ".join(f"{item['name']} {item['before'] or '없음'} → {item['after'] or '없음'}" for item in changes)
