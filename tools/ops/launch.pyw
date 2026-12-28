"""바탕 화면 아이콘이 실행하는 파일. 검은 창이 없으므로 오류를 알림창으로 보여 준다.

설치 파일로 깔았으면 함께 넣은 Python과 Git을 쓴다. 폴더 모양은 tools/installer/README.md에 있다.
"""
import argparse
import os
import shutil
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 설치 파일의 Git. PC에 Git이 없어도 업데이트와 배포가 되게 PATH 맨 앞에 둔다. 다시 켤 때도 이어받는다
BUNDLED_GIT = Path(sys.executable).resolve().parent.parent / "git" / "cmd"
if (BUNDLED_GIT / "git.exe").exists():
    os.environ["PATH"] = f"{BUNDLED_GIT}{os.pathsep}{os.environ.get('PATH', '')}"

PORT = 8091
MUTEX = "JetsonOpsRunning"  # 설치 파일이 이 이름으로 켜진 앱을 알아보고 닫아 달라고 한다(jetson-ops.iss의 AppMutex)


def hold_mutex():
    """창이 없는 프로그램이라 설치 파일이 켜진 것을 모른다. 켜져 있는 동안 이름표를 걸어 둔다."""
    import ctypes
    return ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX)


def alert(text):
    """tkinter 없이 윈도우 알림창을 띄운다."""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, "EdgeDeck", 0x10 | 0x40000)  # 오류 아이콘, 맨 위


def read_port(argv):
    """--port N이 있으면 그 포트를, 없으면 기본 포트(8091)를 돌려준다."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--port", type=int, default=PORT)
    args, _ = parser.parse_known_args(argv)
    return args.port


def separate_dev_data(port):
    """개발용으로 켠 앱(정식 포트가 아님)은 데이터 폴더를 따로 쓴다. 시험하다 정식 앱의 보드 목록을 망가뜨리지 않는다.

    처음 한 번만 정식 앱의 설정을 복사해 와서 보드를 다시 적지 않게 한다. 그 뒤로는 서로 영향을 주지 않는다.
    """
    import paths
    if port == PORT or os.environ.get(paths.DATA_ENV):
        return
    real = paths.data()
    dev = real.with_name(real.name + " Dev")
    if not dev.exists():
        dev.mkdir(parents=True)
        if (real / "settings.json").is_file():
            shutil.copyfile(real / "settings.json", dev / "settings.json")
    os.environ[paths.DATA_ENV] = str(dev)  # 여기서 여는 실험실과 다시 켠 앱도 이어받는다


def main():
    port = read_port(sys.argv[1:])
    # 설치 파일은 정식 포트(8091)의 앱만 닫으면 된다. 개발용 포트(예: 8093)는 설치 뮤텍스를 걸지 않는다
    mutex = hold_mutex() if port == PORT else None  # noqa: F841  프로그램이 끝날 때까지 쥐고 있어야 한다
    try:
        separate_dev_data(port)
        from errors import BoardError
        from session import Session
        from web import bring_to_front, is_already_open, open_window, serve
    except Exception:
        return alert("앱 파일을 읽지 못했습니다. 다시 설치해 주세요.\n\n" + traceback.format_exc()[-1500:])
    url = f"http://127.0.0.1:{port}"
    try:
        if is_already_open(url):  # 아이콘을 또 눌렀다. 새로 띄우지 않고 열린 창을 보여 준다
            return (bring_to_front() if port == PORT else False) or open_window(url)
        # 저장한 주소가 있으면 그 보드, 없으면 첫 화면. 고르고 바꾸는 것은 모두 같은 프로그램 안에서 한다
        serve(Session.from_settings(), port)
    except BoardError as error:
        alert(str(error))
    except Exception:  # 아무 말 없이 꺼지면 왜 안 열리는지 알 수 없다
        alert("예상하지 못한 오류입니다.\n\n" + traceback.format_exc()[-1500:])


if __name__ == "__main__":
    main()
