'''只允許同時執行一個 Downloader。

同時開兩個會互相覆蓋 settings.json、下載紀錄，也可能重複下載同一個檔案。
第二次啟動時改為把已開啟的視窗叫到最前面，然後結束。
'''

import ctypes
import sys
import time

MUTEX_NAME = "Local\\Downloader_SingleInstance_SeanHsu324"
ACTIVATE_EVENT_NAME = "Local\\Downloader_Activate_SeanHsu324"   # 第二次啟動時通知已開啟的程式顯示主視窗
WINDOW_TITLE = "Downloader"
_ERROR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002
_WAIT_OBJECT_0 = 0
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


def listen_for_activation(callback):
    """背景等待「第二次啟動」的通知；收到時呼叫 callback（在背景執行緒，呼叫端自行轉回主執行緒）。

    主視窗關閉、只剩靈動島時視窗是隱藏的，用 FindWindow 找不到，所以改用具名事件通知。
    """
    if sys.platform != "win32":
        return
    import threading
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateEventW.restype = ctypes.c_void_p
    handle = kernel32.CreateEventW(None, False, False, ACTIVATE_EVENT_NAME)
    if not handle:
        return

    def wait():
        while kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF) == _WAIT_OBJECT_0:
            callback()
    threading.Thread(target=wait, name="ActivateListener", daemon=True).start()


def activate_existing_window(timeout: float = 5.0) -> bool:
    """把已開啟的 Downloader 主視窗還原並移到最前面。

    另一個實例可能還在啟動畫面（主視窗尚未顯示），所以等待一小段時間。
    """
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenEventW.restype = ctypes.c_void_p
    deadline = time.monotonic() + timeout
    while True:
        event = kernel32.OpenEventW(_EVENT_MODIFY_STATE, False, ACTIVATE_EVENT_NAME)
        if event:
            kernel32.SetEvent(ctypes.c_void_p(event))
            kernel32.CloseHandle(ctypes.c_void_p(event))
            return True
        if time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    # 舊版沒有事件：改用找視窗的方式
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    deadline = time.monotonic() + 1.0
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
