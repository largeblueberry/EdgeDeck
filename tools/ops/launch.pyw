"""바탕 화면 아이콘이 실행하는 파일. 검은 창이 없으므로 오류를 알림창으로 보여 준다."""
import sys
import tkinter
import traceback
from pathlib import Path
from tkinter import messagebox, simpledialog

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ops import BoardError, load_address, save_address
from web import TITLE, serve

PORT = 8091


def dialog(show, text, **options):
    """알림창이 필요한 동안에만 창을 만든다. 숨긴 창을 계속 두면 윈도우가 응답 없는 프로그램으로 본다."""
    window = tkinter.Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    try:
        return show(TITLE, text, parent=window, **options)
    finally:
        window.destroy()


def ask_address():
    """처음 한 번만 묻는다. 취소하면 None."""
    while True:
        address = dialog(simpledialog.askstring, "보드 주소를 적어 주세요. (예: 계정@192.168.0.10)")
        if address is None:
            return None
        try:
            save_address(address.strip())
            return address.strip()
        except BoardError as error:
            dialog(messagebox.showerror, str(error))


def main():
    try:
        address = load_address() or ask_address()
        if address:
            serve(address, PORT)
    except BoardError as error:
        dialog(messagebox.showerror, str(error))
    except Exception:  # 아무 말 없이 꺼지면 왜 안 열리는지 알 수 없다
        dialog(messagebox.showerror, "예상하지 못한 오류입니다.\n\n" + traceback.format_exc()[-1500:])


if __name__ == "__main__":
    main()
