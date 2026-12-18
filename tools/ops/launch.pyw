"""바탕 화면 아이콘이 실행하는 파일. 검은 창이 없으므로 오류를 알림창으로 보여 준다.

설치 파일로 깔았으면 함께 넣은 Python과 Git을 쓴다. 폴더 모양은 tools/installer/README.md에 있다.
"""
import os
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
DEMO = "JETSON_OPS_DEMO"  # 예시로 둘러보는 중. 업데이트하고 다시 켜져도 첫 화면으로 돌아가지 않는다
MUTEX = "JetsonOpsRunning"  # 설치 파일이 이 이름으로 켜진 앱을 알아보고 닫아 달라고 한다(jetson-ops.iss의 AppMutex)


def hold_mutex():
    """창이 없는 프로그램이라 설치 파일이 켜진 것을 모른다. 켜져 있는 동안 이름표를 걸어 둔다."""
    import ctypes
    return ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX)


def alert(text):
    """tkinter 없이 윈도우 알림창을 띄운다."""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, "Jetson Ops", 0x10 | 0x40000)  # 오류 아이콘, 맨 위


def serve_demo(serve, **options):
    import demo
    import web
    demo.pretend()
    shown = web.read_state
    web.read_state = lambda address: {**shown(address), "first_screen": True}  # 첫 화면으로 돌아갈 수 있다. demo.py로 직접 열면 없다
    os.environ[DEMO] = "1"  # 다시 켤 때 이어받는다
    serve("demo", PORT, **options)


def main():
    mutex = hold_mutex()  # noqa: F841  프로그램이 끝날 때까지 쥐고 있어야 한다
    try:
        from ops import BoardError, load_address
        from web import FIRST_SCREEN, bring_to_front, is_already_open, open_window, serve
    except Exception:
        return alert("앱 파일을 읽지 못했습니다. 다시 설치해 주세요.\n\n" + traceback.format_exc()[-1500:])
    url = f"http://127.0.0.1:{PORT}"
    try:
        if is_already_open(url):  # 아이콘을 또 눌렀다. 첫 화면이든 본 화면이든 새로 띄우지 않고 열린 창을 보여 준다
            return bring_to_front() or open_window(url)
        address = load_address()  # 저장한 주소가 있으면 예시보다 먼저다. 예시 화면의 설정에서 주소를 적으면 여기로 온다
        back = bool(os.environ.pop(FIRST_SCREEN, None))  # 예시 화면에서 "첫 화면으로"를 눌렀다. 그 창이 첫 화면으로 온다
        if back:
            os.environ.pop(DEMO, None)
        if not address and os.environ.get(DEMO):
            return serve_demo(serve)
        if not address:
            import start
            try:
                choice = start.ask(open_window, url, port=PORT, show=not back)
            except OSError as error:
                if getattr(error, "winerror", None) == 10014:  # 다시 시도해도 끝내 못 열었다(start.PatientBind)
                    return alert("이 PC에서 포트를 열지 못했습니다. 잠시 뒤 다시 열어 주세요. 계속되면 PC를 다시 시작해 주세요.")
                if getattr(error, "winerror", None) != 10048:  # "이미 쓰는 중"이 아니면 아래에서 오류 그대로 보여 준다
                    raise
                # 이 앱은 앞에서 걸렀다. 다른 프로그램이 포트를 쓰고 있다
                return alert(f"다른 프로그램이 포트 {PORT}을(를) 쓰고 있어 열 수 없습니다. 그 프로그램을 닫고 다시 열어 주세요.")
            if not choice:
                return
            kind, address = choice
            if kind == "demo":
                return serve_demo(serve, show=lambda url: None)
            # 첫 화면의 창이 본 화면으로 넘어온다. 창을 하나 더 띄우지 않는다
            return serve(address, PORT, show=lambda url: None)
        serve(address, PORT)
    except BoardError as error:
        alert(str(error))
    except Exception:  # 아무 말 없이 꺼지면 왜 안 열리는지 알 수 없다
        alert("예상하지 못한 오류입니다.\n\n" + traceback.format_exc()[-1500:])


if __name__ == "__main__":
    main()
