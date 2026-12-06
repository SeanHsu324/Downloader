'''下載清單頁：「進行中」（排隊中與進行中的下載）與「紀錄」兩個分頁。'''

import os
import subprocess
from tkinter import messagebox

import customtkinter as ctk

from modules import download as engine  # type: ignore
from modules import download_queue as dq  # type: ignore
from modules.download import format_eta, format_speed  # type: ignore
from ui import theme as t
from ui.glass import GlassSegmented
from ui.errors import explain_error
from ui.widgets import Page, ToolTip, icon_button, menu_button


def open_folder(path, select_file=None):
    """在檔案總管中開啟資料夾；有檔案時直接選取該檔案。"""
    try:
        if select_file and os.path.isfile(select_file):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(select_file)])
        elif path and os.path.isdir(path):
            os.startfile(path)
        else:
            messagebox.showwarning("找不到資料夾", f"資料夾不存在：\n{path}")
    except OSError as error:
        messagebox.showerror("錯誤", f"無法開啟資料夾：{error}")


def describe_item(item) -> tuple:
    """回傳 (狀態文字, 進度 0~1, 詳細說明或 None)。"""
    progress = item.progress
    state = item.state
    if state == dq.WAITING:
        return "等待中", progress.percent / 100, None
    if state == dq.RUNNING:
        parts = []
        if progress.item_count:
            parts.append(f"第 {progress.item_index}/{progress.item_count} 部")
        parts.append(f"{progress.stage} {progress.percent:.0f}%")
        if progress.stage == "下載中":
            speed = format_speed(progress.speed)
            if speed:
                parts.append(speed)
            if progress.eta is not None:
                parts.append(f"剩 {format_eta(progress.eta)}")
        return "　·　".join(parts), progress.percent / 100, None
    if state == dq.PAUSING:
        return "暫停中…", progress.percent / 100, None
    if state == dq.PAUSED:
        return f"已暫停　{progress.percent:.0f}%", progress.percent / 100, None
    if state == dq.CANCELLING:
        return "取消中…", progress.percent / 100, None
    if state == dq.CANCELLED:
        return "已取消", 0, None

    result = item.result
    if state == dq.DONE:
        text = "✓ 完成"
        if result and result.skipped:
            text += f"（{result.skipped} 部已存在，略過）"
        if result and result.warnings:
            text += f"　⚠ {result.warnings[0]}"
        return text, 1, None
    title, detail = explain_error(result.message if result else "")
    if state == dq.PARTIAL:
        return f"◐ 部分完成：{len(result.errors)} 部失敗（{title}）", 1, detail
    return f"✗ {title}　（滑鼠移到這裡看原因）", 0, detail


class QueueRow(ctk.CTkFrame):
    def __init__(self, master, page, item):
        super().__init__(master, fg_color=t.GLASS_CARD, border_width=1, border_color=t.GLASS_BORDER, corner_radius=t.CARD_RADIUS)
        self.page = page
        self.item = item
        self.detail = None
        self.grid_columnconfigure(0, weight=1)

        kind = {engine.KIND_PLAYLIST: "播放清單", engine.KIND_CHANNEL: "頻道"}.get(item.request.kind)
        media = "MP3" if item.request.media == "mp3" else "MP4"
        self.title_label = ctk.CTkLabel(self, text=item.title, anchor="w", font=t.FONT_H2)
        self.title_label.grid(row=0, column=0, sticky="ew", padx=(18, 8), pady=(14, 0))
        self.tag_label = ctk.CTkLabel(self, text=f"{media}" + (f" · {kind}" if kind else ""), font=t.FONT_SMALL,
                                      text_color=t.MUTED_TEXT, anchor="w")
        self.tag_label.grid(row=1, column=0, sticky="ew", padx=18)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=0, column=1, rowspan=2, padx=(0, 14), pady=(14, 0), sticky="ne")
        self.toggle_button = icon_button(buttons, page.theme, t.Icon.PAUSE, self._toggle, lambda: self._toggle_tip(),
                                         size=34, accent=False)
        self.toggle_button.pack(side="left", padx=3)
        self.remove_button = icon_button(buttons, page.theme, t.Icon.CANCEL, self._cancel_or_remove,
                                         lambda: "移除" if self.item.state in dq.FINISHED_STATES else "取消下載",
                                         size=34, accent=False)
        self.remove_button.configure(fg_color="transparent")
        self.remove_button.pack(side="left", padx=3)
        # 右鍵：開啟資料夾（完成後主按鈕也會變成開啟資料夾）
        for widget in (self, self.title_label, self.tag_label):
            widget.bind("<Button-3>", self._context_menu)

        self.bar = page.theme.progress(ctk.CTkProgressBar(self, height=8))
        self.bar.set(0)
        self.bar.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18, pady=(10, 0))
        self.status_label = ctk.CTkLabel(self, text="", anchor="w", font=t.FONT_SMALL, text_color=t.MUTED_TEXT)
        self.status_label.grid(row=3, column=0, columnspan=2, sticky="ew", padx=18, pady=(4, 12))
        ToolTip(self.status_label, lambda: self.detail)
        self.bind("<Configure>", lambda e: self.title_label.configure(wraplength=max(200, e.width - 170)))
        self.refresh()

    def refresh(self):
        if self.title_label.cget("text") != self.item.title:
            self.title_label.configure(text=self.item.title)
        text, value, self.detail = describe_item(self.item)
        self.status_label.configure(text=text)
        self.bar.set(max(0.0, min(value, 1.0)))
        state = self.item.state
        if state in (dq.RUNNING, dq.WAITING):
            self.toggle_button.configure(text=t.Icon.PAUSE, state="normal")
        elif state in (dq.PAUSED, dq.FAILED, dq.PARTIAL, dq.CANCELLED):
            self.toggle_button.configure(text=t.Icon.PLAY if state == dq.PAUSED else t.Icon.RETRY, state="normal")
        elif state == dq.DONE:
            self.toggle_button.configure(text=t.Icon.FOLDER, state="normal")
        else:
            self.toggle_button.configure(state="disabled")
        self.remove_button.configure(state="disabled" if state in (dq.PAUSING, dq.CANCELLING) else "normal")

    def _toggle_tip(self):
        state = self.item.state
        if state in (dq.RUNNING, dq.WAITING):
            return "暫停"
        if state == dq.DONE:
            return "開啟資料夾"
        return "繼續下載" if state == dq.PAUSED else "重新下載"

    def _toggle(self):
        queue = self.page.app.queue
        if self.item.state in (dq.RUNNING, dq.WAITING):
            queue.pause(self.item)
        elif self.item.state == dq.DONE:
            self._open()
        else:
            queue.resume(self.item)

    def _context_menu(self, event):
        menu = self.page.row_menu
        menu.delete(0, "end")
        menu.add_command(label="  開啟資料夾  ", command=self._open)
        menu.add_command(label="  移除  " if self.item.state in dq.FINISHED_STATES else "  取消下載  ",
                         command=self._cancel_or_remove)
        menu.post(event.x_root, event.y_root)

    def _cancel_or_remove(self):
        queue = self.page.app.queue
        if self.item.state in dq.FINISHED_STATES:
            queue.remove(self.item)
        elif messagebox.askyesno("取消下載", f"確定要取消下載嗎？\n\n{self.item.title}"):
            queue.cancel(self.item)

    def _open(self):
        files = self.item.result.files if self.item.result else []
        open_folder(self.item.request.folder, files[0] if len(files) == 1 else None)


TABS = {"active": "進行中", "history": "紀錄"}


class QueuePage(Page):
    title = "下載清單"
    subtitle = "暫停後繼續會從中斷處接著下載"

    def __init__(self, app):
        super().__init__(app)
        from ui.pages.history import HistoryView
        self.rows = {}
        self.tab = "active"

        # 標題列右側：分頁切換 + 各分頁自己的按鈕
        import tkinter as tk
        self.row_menu = self.theme.menu(tk.Menu(self, tearoff=0))
        self.active_actions = ctk.CTkFrame(self.actions, fg_color="transparent")
        menu_button(self.active_actions, self.theme, lambda: [
            ("全部暫停", self._pause_all, self._count(dq.RUNNING, dq.WAITING)),
            ("全部繼續", self._resume_all, self._count(dq.PAUSED)),
            None,
            ("清除已完成", app.queue.clear_finished, self._count(*dq.FINISHED_STATES)),
        ]).pack(side="right")
        self.history_actions = ctk.CTkFrame(self.actions, fg_color="transparent")
        menu_button(self.history_actions, self.theme, [("清除紀錄", lambda: self.history.clear())]).pack(side="right")
        # 分頁切換放在內容區的第一列（不和標題、按鈕擠在一起），右邊是狀態摘要
        tab_row = ctk.CTkFrame(self.body, fg_color="transparent")
        tab_row.pack(fill="x", pady=(0, 10), padx=(0, 6))
        self.tab_button = self.theme.segmented(GlassSegmented(
            tab_row, values=list(TABS.values()), font=t.FONT_BODY, height=32,
            command=lambda label: self.show_tab(next(k for k, v in TABS.items() if v == label))))
        self.tab_button.pack(side="left")
        self.summary_label = ctk.CTkLabel(tab_row, text="", anchor="e", font=t.FONT_SMALL, text_color=t.MUTED_TEXT)
        self.summary_label.pack(side="right")

        self.active_view = ctk.CTkFrame(self.body, fg_color="transparent")
        self.list = ctk.CTkScrollableFrame(self.active_view, fg_color="transparent")
        self.list.pack(fill="both", expand=True)
        # 空清單：一張帶光暈的提示卡片
        from ui.glow import GlowCard
        self.empty_label = GlowCard(self.list, band=80, height=220)
        ctk.CTkLabel(self.empty_label, text="目前沒有下載項目", font=t.FONT_H2, fg_color=t.CARD_BG).pack(
            pady=(40, 4))
        ctk.CTkLabel(self.empty_label, text="在「下載」頁貼上網址並按「加入下載」", font=t.FONT_BODY,
                     text_color=t.MUTED_TEXT, fg_color=t.CARD_BG).pack()
        go = icon_button(self.empty_label, self.theme, None, lambda: app.show("download"), text="前往下載", size=38)
        go.configure(width=120)
        go.pack(pady=(18, 24))
        self.empty_label.blend(go)
        self.history = HistoryView(self.body, self)
        self.rebuild()
        self.show_tab("active")

    def show_tab(self, name):
        """切換分頁；從其他頁呼叫時一併切到這一頁。"""
        self.tab = name
        self.tab_button.set(TABS[name])
        active = name == "active"
        (self.history if active else self.active_view).pack_forget()
        (self.history_actions if active else self.active_actions).pack_forget()
        (self.active_view if active else self.history).pack(fill="both", expand=True)
        (self.active_actions if active else self.history_actions).pack(side="right")
        self.summary_label.configure(text="" if not active else self.summary_label.cget("text"))
        if active:
            self._update_summary()
        else:
            self.history.on_show()
        if getattr(self.app, "current_page", None) not in (None, self):
            self.app.show("queue")

    def _count(self, *states):
        return sum(1 for item in self.app.queue.items if item.state in states)

    def _pause_all(self):
        for item in list(self.app.queue.items):
            if item.state in (dq.RUNNING, dq.WAITING):
                self.app.queue.pause(item)

    def _resume_all(self):
        for item in list(self.app.queue.items):
            if item.state == dq.PAUSED:
                self.app.queue.resume(item)

    def on_queue_change(self, item):
        """佇列回呼（主執行緒）。item 為 None 代表清單結構改變。"""
        if item is not None and item.id in self.rows and item in self.app.queue.items:
            self.rows[item.id].refresh()
            self._update_summary()
        else:
            self.rebuild()

    def rebuild(self):
        items = self.app.queue.items
        for item_id in list(self.rows):
            if not any(i.id == item_id for i in items):
                self.rows.pop(item_id).destroy()
        for item in items:
            if item.id not in self.rows:
                self.rows[item.id] = QueueRow(self.list, self, item)
                self.rows[item.id].pack(fill="x", pady=4, padx=(0, 6))
        if items:
            self.empty_label.pack_forget()
        else:
            self.empty_label.pack(fill="x", pady=(4, 0), padx=(0, 6))
        self._update_summary()

    def _update_summary(self):
        items = self.app.queue.items
        if not items:
            self.summary_label.configure(text="")
            return
        count = lambda *states: sum(1 for i in items if i.state in states)
        self.summary_label.configure(
            text=f"下載中 {count(dq.RUNNING)}　·　等待 {count(dq.WAITING)}　·　暫停 {count(dq.PAUSED)}"
                 f"　·　完成 {count(dq.DONE, dq.PARTIAL)}　·　失敗 {count(dq.FAILED)}")
