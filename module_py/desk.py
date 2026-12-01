'''靈動島的小功能（不含介面）：剪貼簿紀錄、檔案架、提醒事項、專注計時器、電腦狀態。

資料檔都放在安裝資料夾：
    island_clipboard.json  只保存「釘選」的剪貼簿項目（一般紀錄只留在記憶體，避免密碼等內容寫進硬碟）
    island_shelf.json      檔案架上的檔案路徑
    island_reminders.json  提醒事項
'''

import ctypes
import os
import time
import uuid
from ctypes import wintypes

from . import config

CLIPBOARD_PATH = os.path.join(config.INSTALL_DIR, "island_clipboard.json")
SHELF_PATH = os.path.join(config.INSTALL_DIR, "island_shelf.json")
REMINDERS_PATH = os.path.join(config.INSTALL_DIR, "island_reminders.json")
CLIPBOARD_LIMIT = 30
CLIPBOARD_MAX_CHARS = 5000


def _save(path, data):
    try:
        config.write_json(path, data)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 剪貼簿紀錄
# ---------------------------------------------------------------------------

def clipboard_sequence():
    """Windows 的剪貼簿序號：內容改變才會變，用來避免每次都讀取剪貼簿。"""
    try:
        return ctypes.windll.user32.GetClipboardSequenceNumber()
    except Exception:
        return None


class ClipboardHistory:
    def __init__(self, path=CLIPBOARD_PATH):
        self.path = path
        data = config.read_json(path)
        pinned = data.get("pinned")
        self.pinned = [t for t in pinned if isinstance(t, str)] if isinstance(pinned, list) else []
        self.items = []             # 最新的在前，不含已釘選的

    def add(self, text):
        """加入一筆（重複的移到最前面）；回傳是否為新內容。"""
        if not isinstance(text, str):
            return False
        text = text.strip()
        if not text or len(text) > CLIPBOARD_MAX_CHARS:
            return False
        if text in self.pinned:
            return False
        is_new = not self.items or self.items[0] != text
        if text in self.items:
            self.items.remove(text)
        self.items.insert(0, text)
        del self.items[CLIPBOARD_LIMIT:]
        return is_new

    def pin(self, text):
        if text in self.items:
            self.items.remove(text)
        if text not in self.pinned:
            self.pinned.insert(0, text)
            _save(self.path, {"pinned": self.pinned})

    def unpin(self, text):
        if text in self.pinned:
            self.pinned.remove(text)
            self.items.insert(0, text)
            _save(self.path, {"pinned": self.pinned})

    def remove(self, text):
        if text in self.items:
            self.items.remove(text)
        if text in self.pinned:
            self.pinned.remove(text)
            _save(self.path, {"pinned": self.pinned})

    def clear(self):
        """清除一般紀錄（保留釘選）。"""
        self.items = []

    def entries(self):
        """[(文字, 是否釘選)]，釘選的在前。"""
        return [(t, True) for t in self.pinned] + [(t, False) for t in self.items]


# ---------------------------------------------------------------------------
# 檔案架
# ---------------------------------------------------------------------------

class FileShelf:
    def __init__(self, path=SHELF_PATH):
        self.path = path
        data = config.read_json(path)
        files = data.get("files")
        self.files = [f for f in files if isinstance(f, str)] if isinstance(files, list) else []

    def _save(self):
        _save(self.path, {"files": self.files})

    def add(self, paths):
        """加入檔案（資料夾也可以）；回傳實際加入的數量。"""
        added = 0
        keys = {os.path.normcase(f) for f in self.files}
        for path in paths:
            path = os.path.normpath(path)
            if os.path.exists(path) and os.path.normcase(path) not in keys:
                self.files.insert(0, path)
                keys.add(os.path.normcase(path))
                added += 1
        if added:
            self._save()
        return added

    def remove(self, path):
        self.files = [f for f in self.files if os.path.normcase(f) != os.path.normcase(path)]
        self._save()

    def clear(self):
        self.files = []
        self._save()

    def prune(self):
        """移除已經不存在的檔案。"""
        before = len(self.files)
        self.files = [f for f in self.files if os.path.exists(f)]
        if len(self.files) != before:
            self._save()


# ---------------------------------------------------------------------------
# 提醒事項
# ---------------------------------------------------------------------------

class Reminders:
    def __init__(self, path=REMINDERS_PATH):
        self.path = path
        data = config.read_json(path)
        items = data.get("items")
        self.items = [r for r in items if isinstance(r, dict) and isinstance(r.get("due"), (int, float))
                      and isinstance(r.get("text"), str)] if isinstance(items, list) else []

    def _save(self):
        self.items.sort(key=lambda r: r["due"])
        _save(self.path, {"items": self.items})

    def add(self, text, due):
        item = {"id": uuid.uuid4().hex[:10], "text": text.strip() or "提醒", "due": float(due), "fired": False}
        self.items.append(item)
        self._save()
        return item

    def remove(self, item_id):
        self.items = [r for r in self.items if r["id"] != item_id]
        self._save()

    def snooze(self, item_id, minutes):
        for item in self.items:
            if item["id"] == item_id:
                item["due"] = time.time() + minutes * 60
                item["fired"] = False
        self._save()

    def due(self, now=None):
        """到期、還沒提醒過的項目（標記為已提醒）。"""
        now = now or time.time()
        fired = [r for r in self.items if not r.get("fired") and r["due"] <= now]
        for item in fired:
            item["fired"] = True
        if fired:
            self._save()
        return fired

    def upcoming(self):
        return [r for r in self.items if not r.get("fired")]


def parse_time(text, now=None):
    """「10」「1:30」「14:30」→ 到期時間戳。

    純數字＝幾分鐘後；含冒號且小於 24 時＝今天（已過則明天）的時刻；「1:30」視為時刻 01:30。
    格式不對時回傳 None。
    """
    now = now or time.time()
    text = (text or "").strip().replace("：", ":")
    if not text:
        return None
    if text.isdigit():
        minutes = int(text)
        return now + minutes * 60 if 0 < minutes <= 24 * 60 else None
    if ":" in text:
        try:
            hour, minute = (int(part) for part in text.split(":", 1))
        except ValueError:
            return None
        if not (0 <= hour < 24 and 0 <= minute < 60):
            return None
        local = time.localtime(now)
        target = time.mktime((local.tm_year, local.tm_mon, local.tm_mday, hour, minute, 0, 0, 0, -1))
        return target if target > now else target + 24 * 3600
    return None


# ---------------------------------------------------------------------------
# 專注計時器
# ---------------------------------------------------------------------------

class FocusTimer:
    """番茄鐘：專注 / 休息兩段交替。"""

    FOCUS, BREAK = "focus", "break"

    def __init__(self, focus_minutes=25, break_minutes=5):
        self.lengths = {self.FOCUS: focus_minutes * 60, self.BREAK: break_minutes * 60}
        self.phase = self.FOCUS
        self.remaining = self.lengths[self.FOCUS]
        self.running = False
        self._ends_at = None

    def start(self):
        if not self.running:
            self._ends_at = time.monotonic() + self.remaining
            self.running = True

    def pause(self):
        if self.running:
            self.remaining = max(0.0, self._ends_at - time.monotonic())
            self.running = False

    def reset(self):
        self.running = False
        self.phase = self.FOCUS
        self.remaining = self.lengths[self.FOCUS]

    def tick(self):
        """更新剩餘時間；一段結束時切到下一段並回傳結束的那一段，否則回傳 None。"""
        if not self.running:
            return None
        self.remaining = max(0.0, self._ends_at - time.monotonic())
        if self.remaining > 0:
            return None
        finished = self.phase
        self.phase = self.BREAK if finished == self.FOCUS else self.FOCUS
        self.remaining = self.lengths[self.phase]
        self.running = False
        return finished

    @property
    def fraction(self):
        total = self.lengths[self.phase]
        return 1 - self.remaining / total if total else 0.0


# ---------------------------------------------------------------------------
# 電腦狀態
# ---------------------------------------------------------------------------

class _FILETIME(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class SystemStats:
    """CPU 使用率（兩次取樣的差）與記憶體使用率；只用 Windows API，不需要額外套件。"""

    def __init__(self):
        self._last = None

    @staticmethod
    def _times():
        idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        value = lambda ft: (ft.high << 32) | ft.low
        return value(idle), value(kernel), value(user)

    def cpu(self):
        """0~100；第一次呼叫沒有比較基準，回傳 0。"""
        try:
            now = self._times()
        except Exception:
            return 0.0
        if now is None:
            return 0.0
        last, self._last = self._last, now
        if last is None:
            return 0.0
        idle = now[0] - last[0]
        total = (now[1] - last[1]) + (now[2] - last[2])        # kernel 時間包含 idle
        return max(0.0, min(100.0, (1 - idle / total) * 100)) if total else 0.0

    # --- GPU：效能計數器 GPU Engine(*)/Utilization Percentage ---
    # 和工作管理員一樣：把同一種引擎（3D、影片解碼…）的使用率加總，取最高的那種。

    _PDH_MORE_DATA = 0x800007D2
    _PDH_FMT_DOUBLE = 0x00000200
    _GPU_COUNTER = r"\GPU Engine(*)\Utilization Percentage"

    class _CounterItem(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar_p), ("status", wintypes.DWORD), ("_pad", wintypes.DWORD),
                    ("value", ctypes.c_double)]

    def gpu(self):
        """0~100；沒有 GPU 計數器（例如遠端桌面、舊驅動）時回傳 None。第一次呼叫回傳 0。"""
        try:
            pdh = ctypes.windll.pdh
            if getattr(self, "_gpu_query", None) is None:
                query, counter = ctypes.c_void_p(), ctypes.c_void_p()
                if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)) != 0:
                    return None
                if pdh.PdhAddEnglishCounterW(query, self._GPU_COUNTER, 0, ctypes.byref(counter)) != 0:
                    return None
                pdh.PdhCollectQueryData(query)
                self._gpu_query, self._gpu_counter = query, counter
                return 0.0
            pdh.PdhCollectQueryData(self._gpu_query)
            size, count = wintypes.DWORD(0), wintypes.DWORD(0)
            status = pdh.PdhGetFormattedCounterArrayW(self._gpu_counter, self._PDH_FMT_DOUBLE, ctypes.byref(size),
                                                      ctypes.byref(count), None)
            if (status & 0xFFFFFFFF) != self._PDH_MORE_DATA or not size.value:
                return 0.0
            buffer = ctypes.create_string_buffer(size.value)
            if pdh.PdhGetFormattedCounterArrayW(self._gpu_counter, self._PDH_FMT_DOUBLE, ctypes.byref(size),
                                                ctypes.byref(count), buffer) != 0:
                return 0.0
            items = ctypes.cast(buffer, ctypes.POINTER(self._CounterItem))
            totals = {}
            for i in range(count.value):
                name = items[i].name or ""
                engine = name.split("engtype_")[-1] if "engtype_" in name else "other"
                totals[engine] = totals.get(engine, 0.0) + max(0.0, items[i].value)
            return min(100.0, max(totals.values())) if totals else 0.0
        except Exception:
            return None

    @staticmethod
    def memory():
        """(使用率 0~100, 已用 GB, 總共 GB)。"""
        try:
            status = _MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            total = status.ullTotalPhys / 1024 ** 3
            used = (status.ullTotalPhys - status.ullAvailPhys) / 1024 ** 3
            return float(status.dwMemoryLoad), used, total
        except Exception:
            return 0.0, 0.0, 0.0
