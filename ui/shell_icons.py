"""更新後讓 Windows 重新讀取程式圖示。

檔案總管會把 exe 的圖示記在圖示快取裡；更新把 Downloader.exe 換掉後，桌面捷徑、工作列常常還是顯示舊圖示。
每次啟動時比對 Downloader.exe 的修改時間，和上次不同（剛安裝或剛更新）就請系統重新整理一次。
"""

import ctypes
import os
import subprocess
import sys
import threading

SETTING_KEY = "shell_icon_stamp"
SHCNE_UPDATEITEM = 0x00002000
SHCNE_ASSOCCHANGED = 0x08000000
SHCNF_PATHW = 0x0005
SHCNF_FLUSH = 0x1000
CREATE_NO_WINDOW = 0x08000000


def desktop_shortcuts(exe_path):
    """桌面上指向這個 exe 的捷徑（個人桌面與公用桌面）。"""
    found = []
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
        target = os.path.normcase(os.path.abspath(exe_path))
        for name in ("Desktop", "AllUsersDesktop"):
            folder = shell.SpecialFolders(name)
            if not folder or not os.path.isdir(folder):
                continue
            for entry in os.listdir(folder):
                if entry.lower().endswith(".lnk"):
                    path = os.path.join(folder, entry)
                    try:
                        if os.path.normcase(os.path.abspath(shell.CreateShortCut(path).TargetPath or "")) == target:
                            found.append(path)
                    except Exception:
                        pass
    except Exception:
        pass
    return found


def refresh(exe_path):
    """請檔案總管重新讀取這個 exe 和它的桌面捷徑的圖示。"""
    shell32 = ctypes.windll.shell32
    shell32.SHChangeNotify.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    for path in [exe_path] + desktop_shortcuts(exe_path):
        buffer = ctypes.create_unicode_buffer(path)
        shell32.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW | SHCNF_FLUSH, buffer, None)
    try:        # Windows 10 / 11 內建的「重新整理圖示快取」
        tool = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "ie4uinit.exe")
        if os.path.isfile(tool):
            subprocess.run([tool, "-show"], timeout=20, creationflags=CREATE_NO_WINDOW)
    except Exception:
        pass
    shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, 0, None, None)


def refresh_if_updated(settings, exe_path=None, background=True):
    """exe 和上次啟動時不同（剛安裝、剛更新）才重新整理；回傳有沒有做。只在打包後的程式執行。"""
    if exe_path is None:
        if not getattr(sys, "frozen", False):
            return False
        exe_path = sys.executable
    try:
        stamp = f"{os.path.getmtime(exe_path):.0f}|{os.path.getsize(exe_path)}"
    except OSError:
        return False
    if settings.get(SETTING_KEY) == stamp:
        return False
    settings.set(SETTING_KEY, stamp)

    def work():
        try:
            refresh(exe_path)
        except Exception:
            pass
    if background:
        threading.Thread(target=work, name="shell-icons", daemon=True).start()
    else:
        work()
    return True
