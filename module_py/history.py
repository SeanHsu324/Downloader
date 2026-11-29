'''下載紀錄（download_history.json，存在安裝資料夾）。'''

import os
import time

from . import config

HISTORY_PATH = os.path.join(config.INSTALL_DIR, "download_history.json")
MAX_ENTRIES = 300


class History:
    def __init__(self, path: str = HISTORY_PATH):
        self.path = path
        data = config.read_json(path)
        entries = data.get("entries")
        self.entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []

    def add(self, result, title: str = "") -> dict:
        request = result.request
        entry = {
            "time": time.strftime("%Y-%m-%d %H:%M"),
            "title": title or request.title or request.url,
            "url": request.url,
            "kind": request.kind,
            "media": request.media,
            "status": result.status,
            "folder": request.folder,
            "files": list(result.files),
            "completed": result.completed,
            "errors": len(result.errors),
            "error": result.message,
        }
        self.entries.insert(0, entry)
        del self.entries[MAX_ENTRIES:]
        self.save()
        return entry

    def remove(self, entry: dict):
        if entry in self.entries:
            self.entries.remove(entry)
            self.save()

    def clear(self):
        self.entries = []
        self.save()

    def save(self):
        try:
            config.write_json(self.path, {"entries": self.entries})
        except OSError as error:
            try:
                from .log import logger
                logger.write_log(f"[history] 寫入下載紀錄失敗: {error}")
            except Exception:
                pass
