"""앱 코드와 사용자 데이터의 위치(docs/ARCHITECTURE.md의 "폴더").

앱 코드 폴더는 설치와 업데이트만 바꾼다. 앱은 실행 중에 사용자 데이터 폴더에만 쓴다.
데이터 폴더는 함수로 읽는다. 시험이 JETSON_OPS_DATA로 임시 폴더를 쓰게 할 수 있다.
"""
import os
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent.parent  # 저장소. 설치본에서는 app 폴더
DATA_ENV = "JETSON_OPS_DATA"


def data():
    """%LOCALAPPDATA%\\Jetson Ops. 설치 폴더(%LOCALAPPDATA%\\Programs\\Jetson Ops)와 다르다. 지워도 남는다."""
    chosen = os.environ.get(DATA_ENV)
    if chosen:
        return Path(chosen)
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "Jetson Ops"


def settings():
    return data() / "settings.json"


def results():
    """실험실에서 잰 결과."""
    return data() / "results"


def reports():
    """실험실에서 만든 보고서의 사본."""
    return data() / "reports"


def ask():
    """AI에게 넘기는 글과 원본 기록. 지난 것은 지운다."""
    return data() / "cache" / "ask"


def repos():
    """외부 Git 저장소의 로컬 bare 캐시."""
    return data() / "repos"
