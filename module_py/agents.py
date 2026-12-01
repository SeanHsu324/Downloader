'''AI 助手的工作狀態（不含介面）：Claude Code、Codex CLI。

讀取它們在本機的工作紀錄檔，只看「最後更新時間」與「最後一筆紀錄的類型」判斷狀態，
不讀取、不顯示對話內容，也不傳送到任何地方。
    Claude Code：~/.claude/projects/<專案>/<工作階段>.jsonl
    Codex CLI：  ~/.codex/sessions/**/*.jsonl
'''

import glob
import json
import os
import time

ACTIVE_WINDOW_S = 15 * 60       # 最近 15 分鐘有更新的工作階段才顯示
WORKING_S = 20                  # 這段時間內有寫入＝正在工作
APPROVAL_S = 45                 # 工具呼叫送出後超過這麼久沒有結果，多半在等使用者確認
TAIL_BYTES = 64 * 1024
MAX_SESSIONS = 4

WORKING, TOOL, APPROVAL, DONE, IDLE = "working", "tool", "approval", "done", "idle"
STATUS_TEXT = {
    WORKING: "思考中",
    TOOL: "執行工具中",
    APPROVAL: "等待你確認",
    DONE: "完成，等你回覆",
    IDLE: "閒置",
}
BUSY = {WORKING, TOOL}


def _tail_records(path):
    """檔案最後幾筆 JSON 紀錄（新的在後）。"""
    try:
        with open(path, "rb") as file:
            file.seek(0, os.SEEK_END)
            size = file.tell()
            file.seek(max(0, size - TAIL_BYTES))
            data = file.read().decode("utf-8", errors="ignore")
    except OSError:
        return []
    records = []
    for line in data.splitlines()[1:] if size > TAIL_BYTES else data.splitlines():
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records


def _claude_status(records, age):
    """依最後一筆 user / assistant 紀錄判斷 Claude Code 的狀態。"""
    cwd = ""
    for record in reversed(records):
        cwd = cwd or record.get("cwd") or ""
        kind = record.get("type")
        if kind not in ("user", "assistant"):
            continue
        message = record.get("message") or {}
        if kind == "assistant":
            stop = message.get("stop_reason")
            if stop == "tool_use":
                return (APPROVAL if age > APPROVAL_S else TOOL), cwd
            if stop in ("end_turn", "stop_sequence", "max_tokens"):
                return DONE, cwd
            return (WORKING if age < WORKING_S else DONE), cwd
        return (WORKING if age < 10 * 60 else IDLE), cwd       # 使用者剛送出或工具結果剛回來
    return IDLE, cwd


def _project_name(cwd, folder):
    if cwd:
        return os.path.basename(os.path.normpath(cwd)) or cwd
    # 資料夾名稱是把路徑的 \ 與 : 換成 -，取最後一段
    return folder.rstrip("-").split("-")[-1] or folder


def scan(home=None, now=None):
    """[{"agent", "project", "status", "text", "age", "key"}]，最近更新的在前。"""
    home = home or os.path.expanduser("~")
    now = now or time.time()
    sessions = []
    for path in glob.glob(os.path.join(home, ".claude", "projects", "*", "*.jsonl")):
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            continue
        if age > ACTIVE_WINDOW_S:
            continue
        status, cwd = _claude_status(_tail_records(path), age)
        folder = os.path.basename(os.path.dirname(path))
        if "scratch" in folder.lower() and not cwd:
            continue
        sessions.append({"agent": "Claude Code", "project": _project_name(cwd, folder), "status": status,
                         "text": STATUS_TEXT[status], "age": age, "key": path})
    for path in glob.glob(os.path.join(home, ".codex", "sessions", "**", "*.jsonl"), recursive=True):
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            continue
        if age > ACTIVE_WINDOW_S:
            continue
        cwd = ""
        for record in _tail_records(path)[:1] or []:
            cwd = (record.get("payload") or {}).get("cwd") or record.get("cwd") or ""
        status = WORKING if age < WORKING_S else DONE
        sessions.append({"agent": "Codex", "project": _project_name(cwd, os.path.basename(path)), "status": status,
                         "text": STATUS_TEXT[status], "age": age, "key": path})
    sessions.sort(key=lambda s: s["age"])
    return sessions[:MAX_SESSIONS]


def age_text(seconds):
    if seconds < 60:
        return "剛剛"
    if seconds < 3600:
        return f"{int(seconds // 60)} 分鐘前"
    return f"{int(seconds // 3600)} 小時前"
