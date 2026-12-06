'''下載紀錄：「下載清單」頁的「紀錄」分頁。'''

from tkinter import messagebox

import customtkinter as ctk

from modules import download as engine  # type: ignore
from ui import theme as t
from ui.errors import explain_error
from ui.pages.queue import open_folder
from ui.widgets import ToolTip, icon_button, menu_button

DISPLAY_LIMIT = 100
STATUS_TEXT = {"success": ("✓", "完成"), "partial": ("◐", "部分完成"), "failed": ("✗", "失敗")}


class HistoryRow(ctk.CTkFrame):
    def __init__(self, master, page, entry):
        super().__init__(master, fg_color=t.GLASS_CARD, border_width=1, border_color=t.GLASS_BORDER, corner_radius=t.CARD_RADIUS)
        self.grid_columnconfigure(0, weight=1)
        icon, status = STATUS_TEXT.get(entry.get("status"), ("?", ""))
        media = "MP3" if entry.get("media") == "mp3" else "MP4"
        kind = {engine.KIND_PLAYLIST: " · 播放清單", engine.KIND_CHANNEL: " · 頻道"}.get(entry.get("kind"), "")

        title = ctk.CTkLabel(self, text=f"{icon}  {entry.get('title', '')}", anchor="w", font=t.FONT_H2,
                             justify="left")
        title.grid(row=0, column=0, sticky="ew", padx=(18, 8), pady=(14, 0))
        meta = f"{entry.get('time', '')}　·　{media}{kind}　·　{status}"
        if entry.get("status") != "success" and entry.get("error"):
            meta += f"：{explain_error(entry['error'])[0]}"
        meta_label = ctk.CTkLabel(self, text=meta, font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w")
        meta_label.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 14))
        if entry.get("error"):
            ToolTip(meta_label, lambda: explain_error(entry["error"])[1])

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=0, column=1, rowspan=2, padx=(0, 14))
        icon_button(buttons, page.theme, t.Icon.FOLDER, lambda: open_folder(
            entry.get("folder"), (entry.get("files") or [None])[0] if len(entry.get("files") or []) == 1 else None),
            "開啟資料夾", size=34, accent=False).pack(side="left", padx=3)
        menu_button(buttons, page.theme, [("重新下載", lambda: page.redownload(entry)),
                                          ("刪除這筆紀錄（不會刪除檔案）", lambda: page.remove(entry))],
                    size=34, ghost=True).pack(side="left", padx=3)
        self.bind("<Configure>", lambda e: title.configure(wraplength=max(200, e.width - 160)))


class HistoryView(ctk.CTkFrame):
    """最近完成或失敗的下載；刪除紀錄不會刪除已下載的檔案。"""

    def __init__(self, master, page):
        super().__init__(master, fg_color="transparent")
        self.page = page
        self.app = page.app
        self.theme = page.theme
        self.settings = page.settings
        self._dirty = True
        self.count_label = ctk.CTkLabel(self, text="", anchor="w", font=t.FONT_SMALL, text_color=t.MUTED_TEXT)
        self.count_label.pack(fill="x", pady=(0, 6))
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.pack(fill="both", expand=True)

    def on_show(self):
        if self._dirty:
            self.rebuild()

    def mark_dirty(self):
        self._dirty = True
        if getattr(self.winfo_toplevel(), "current_page", None) is self.page and self.winfo_ismapped():
            self.rebuild()

    def rebuild(self):
        for child in self.list.winfo_children():
            child.destroy()
        entries = self.app.history.entries
        for entry in entries[:DISPLAY_LIMIT]:
            HistoryRow(self.list, self, entry).pack(fill="x", pady=4, padx=(0, 6))
        if not entries:
            ctk.CTkLabel(self.list, text="還沒有下載紀錄", font=t.FONT_BODY, text_color=t.MUTED_TEXT).pack(pady=60)
        shown = f"（顯示最近 {DISPLAY_LIMIT} 筆）" if len(entries) > DISPLAY_LIMIT else ""
        self.count_label.configure(text=f"共 {len(entries)} 筆{shown}" if entries else "")
        self._dirty = False

    def remove(self, entry):
        self.app.history.remove(entry)
        self.rebuild()

    def clear(self):
        if self.app.history.entries and messagebox.askyesno("清除紀錄", "確定要清除所有下載紀錄嗎？\n（已下載的檔案不會被刪除）"):
            self.app.history.clear()
            self.rebuild()

    def redownload(self, entry):
        request = engine.DownloadRequest(
            url=entry["url"], media=entry.get("media", "mp4"), folder=self.settings.download_folder,
            video_format=self.settings.video_format,
            subtitles=entry.get("media") == "mp4" and self.settings.get_bool("subtitles"),
            title=entry.get("title", ""),
        )
        if self.app.queue.find_active_url(request.url):
            messagebox.showinfo("提示", "這個網址已經在下載清單中了。")
            return
        self.app.queue.add(request)
        self.page.show_tab("active")
