"""글을 Windows 클립보드에 직접 넣는다. 창을 닫아도 남는다.

다른 방법은 2026-12-22에 이 노트북에서 확인하고 뺐다. tkinter로 복사한 글은 창을 닫으면 사라졌고,
clip은 글의 인코딩을 짐작해서 짧은 한글이 깨지거나(48개 중 7개) BOM을 붙이면 그 글자가 앞에 남았다.
"""
import ctypes
import time

UNICODE_TEXT, MOVEABLE = 13, 0x0002
TRIES = 20  # 다른 프로그램이 클립보드를 잠깐 쥐고 있을 수 있다


def copy(text):
    """넣지 못하면 OSError."""
    user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.c_void_p
    kernel.GlobalAlloc.argtypes, kernel.GlobalAlloc.restype = [ctypes.c_uint, ctypes.c_size_t], pointer
    kernel.GlobalLock.argtypes, kernel.GlobalLock.restype = [pointer], pointer
    kernel.GlobalUnlock.argtypes = kernel.GlobalFree.argtypes = user.OpenClipboard.argtypes = [pointer]
    user.SetClipboardData.argtypes, user.SetClipboardData.restype = [ctypes.c_uint, pointer], pointer

    data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    for _ in range(TRIES):
        if user.OpenClipboard(None):  # 우리 창을 주인으로 넣으면 창을 닫을 때 tkinter가 빈 글로 덮는다
            break
        time.sleep(0.02)
    else:
        raise OSError("다른 프로그램이 클립보드를 쓰고 있습니다. 잠시 뒤 다시 누르세요.")
    try:
        memory = kernel.GlobalAlloc(MOVEABLE, len(data))
        place = kernel.GlobalLock(memory) if memory else None
        if not place:
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(place, data, len(data))
        kernel.GlobalUnlock(memory)
        user.EmptyClipboard()
        if not user.SetClipboardData(UNICODE_TEXT, memory):  # 성공하면 이 메모리는 Windows의 것이다
            error = ctypes.WinError(ctypes.get_last_error())
            kernel.GlobalFree(memory)
            raise error
    finally:
        user.CloseClipboard()
