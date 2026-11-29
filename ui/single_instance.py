'''只允許同時執行一個 Downloader。

同時開兩個會互相覆蓋 settings.json、下載紀錄，也可能重複下載同一個檔案。
第二次啟動時改為把已開啟的視窗叫到最前面，然後結束。
'''

import ctypes
import sys
import time

MUTEX_NAME = "Local\\Downloader_SingleInstance_SeanHsu324"
WINDOW_TITLE = "Downloader"
_ERROR_ALREADY_EXISTS = 183
_SW_RESTORE = 9

_mutex_handle = None   # 必須保留到程式結束，否則 mutex 會被釋放


def acquire() -> bool:
    """取得單一執行權；已有其他 Downloader 在執行時回傳 False。非 Windows 一律回傳 True。"""
    global _mutex_handle
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True    # 建立失敗時不阻擋啟動
    if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return False
    _mutex_handle = handle
    return True


def activate_existing_window(timeout: float = 5.0) -> bool:
    """把已開啟的 Downloader 主視窗還原並移到最前面。

    另一個實例可能還在啟動畫面（主視窗尚未顯示），所以等待一小段時間。
    """
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    deadline = time.monotonic() + timeout
    while True:
        hwnd = user32.FindWindowW("TkTopLevel", WINDOW_TITLE)
        if hwnd and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            hwnd = ctypes.c_void_p(hwnd)
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, _SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
