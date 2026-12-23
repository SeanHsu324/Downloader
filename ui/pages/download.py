'''下載頁：輸入（或拖曳）網址 → 自動預覽 → 選格式 → 加入下載清單。'''

import io
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
import requests
from PIL import Image

from modules import config  # type: ignore
from modules import download as engine  # type: ignore
from modules import info as info_api  # type: ignore
from modules.renew import tools_ready  # type: ignore
from ui import theme as t
from ui.glass import GlassButton, GlassSegmented
from ui.errors import explain_error
from ui.widgets import Page, ToolTip, menu_button

THUMB_SIZE = (240, 135)
PREVIEW_DELAY_MS = 600
MEDIA_LABELS = {"mp4": "MP4 影片", "mp3": "MP3 音訊"}


class DownloadPage(Page):
    title = "下載影片"
    subtitle = "單一影片、播放清單與整個頻道，支援上千個影音網站"

    def __init__(self, app):
        super().__init__(app)
        self.info = None
        self._preview_token = 0
        self._preview_after = None
        self._last_clipboard = None
        self._thumb_image = None
        self._placeholder_image = ctk.CTkImage(
            light_image=Image.new("RGB", THUMB_SIZE, "#D0D0D0"),
            dark_image=Image.new("RGB", THUMB_SIZE, "#3A3A3A"), size=THUMB_SIZE)

        body = self.body
        body.grid_columnconfigure(0, weight=1)

        # --- 主卡片：網址 → 預覽 → 格式與「加入下載」（放在底部的光暈上）---
        # 玻璃卡片：透出背後的光源（主視窗的透明色）
        hero = self.hero = ctk.CTkFrame(body, fg_color=t.GLASS_CARD, border_width=1, border_color=t.GLASS_BORDER,
                                        corner_radius=t.CARD_RADIUS)
        hero.grid(row=0, column=0, sticky="ew")
        hero.grid_columnconfigure(2, weight=1)
        self.url_var = tk.StringVar()
        self.url_box = ctk.CTkEntry(hero, textvariable=self.url_var, height=50, font=(t.FONT_FAMILY, 17),
                                    border_width=0, fg_color=t.GLASS_CARD, corner_radius=12)
        self.url_box.grid(row=0, column=0, columnspan=4, sticky="ew", padx=12, pady=(14, 0))
        self.url_box.bind("<Return>", lambda _e: self.add_to_queue())
        self.url_box.bind("<Button-3>", self._show_edit_menu)
        self.url_var.trace_add("write", lambda *_: (self._schedule_preview(), self._update_controls()))
        # 綁定變數的 CTkEntry 不顯示提示文字，自己放一個
        self.hint_label = ctk.CTkLabel(hero, text="貼上影片網址，或把網址拖曳到視窗中", font=(t.FONT_FAMILY, 17),
                                       text_color=t.MUTED_TEXT, fg_color=t.GLASS_CARD, anchor="w", cursor="xterm")
        self.hint_label.place(in_=self.url_box, x=10, rely=0.5, anchor="w")
        self.hint_label.bind("<Button-1>", lambda _e: self.url_box.focus_set())

        self.preview = ctk.CTkFrame(hero, fg_color=t.ROW_BG, corner_radius=16)
        self.preview.grid(row=1, column=0, columnspan=4, sticky="ew", padx=20, pady=(8, 0))
        self.preview.grid_columnconfigure(1, weight=1)
        self.thumb_label = ctk.CTkLabel(self.preview, text="", image=self._placeholder_image, corner_radius=10)
        self.thumb_label.grid(row=0, column=0, rowspan=3, padx=(12, 0), pady=12)
        self.title_label = ctk.CTkLabel(self.preview, text="", font=t.FONT_H2, anchor="w", justify="left")
        self.title_label.grid(row=0, column=1, sticky="ew", padx=(18, 16), pady=(16, 4))
        self.meta_label = ctk.CTkLabel(self.preview, text="", font=t.FONT_BODY, anchor="w", justify="left",
                                       text_color=t.MUTED_TEXT)
        self.meta_label.grid(row=1, column=1, sticky="new", padx=(18, 16), pady=(0, 16))
        self.preview.grid_rowconfigure(2, weight=1)
        self.preview.bind("<Configure>", self._on_preview_resize)
        self.preview.grid_remove()

        self.media_button = self.theme.segmented(GlassSegmented(
            hero, values=list(MEDIA_LABELS.values()), command=self._on_media_change,
            font=t.FONT_BUTTON, height=t.CONTROL_HEIGHT))
        self.media_button.grid(row=2, column=0, sticky="w", padx=(20, 8), pady=(28, 20))
        self.media_button.set(MEDIA_LABELS[self.settings.get("last_media")])
        # 畫質：還沒有網址時停用
        self.quality_menu = self.theme.option(ctk.CTkOptionMenu(
            hero, values=list(config.VIDEO_QUALITY_FORMATS), command=self._on_quality_change,
            width=130, height=t.CONTROL_HEIGHT, font=t.FONT_BODY, dropdown_font=t.FONT_BODY),
            active=lambda: self.info is not None and bool(self.info.heights))
        self.quality_menu.grid(row=2, column=1, sticky="w", pady=(28, 20))
        self.quality_menu.set(self.settings.quality_label)
        ToolTip(self.quality_menu, "畫質（只用於 MP4）")
        self.add_button = self.theme.button(GlassButton(
            hero, text="加入下載", width=150, height=44, font=t.FONT_BIG_BUTTON, command=self.add_to_queue))
        self.add_button.grid(row=2, column=3, sticky="e", padx=20, pady=(24, 18))

        # --- 卡片下方：字幕、儲存位置（點一下彈出選單：開啟 / 變更）---
        options = ctk.CTkFrame(body, fg_color="transparent")
        options.grid(row=1, column=0, sticky="ew", pady=(14, 0), padx=4)
        self.subtitles_var = ctk.StringVar(value=self.settings.get("subtitles"))
        self.subtitles_box = self.theme.field(ctk.CTkCheckBox(
            options, text="下載字幕（中 / 英）", variable=self.subtitles_var, onvalue="True", offvalue="False",
            command=lambda: self.settings.set("subtitles", self.subtitles_var.get()), font=t.FONT_BODY))
        self.subtitles_box.pack(side="left")
        ToolTip(self.subtitles_box, "下載 mp4 時一併下載字幕：嵌入影片，並另存 .srt 檔。")
        self.folder_button = menu_button(options, self.theme, [
            ("開啟資料夾", lambda: os.startfile(self.settings.download_folder)
             if os.path.isdir(self.settings.download_folder) else None),
            ("變更下載位置…", self._choose_folder),
        ], text="", size=32)
        self.folder_button.configure(font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="e")
        self.folder_button.pack(side="right")
        ctk.CTkLabel(options, text="儲存到", font=t.FONT_SMALL, text_color=t.MUTED_TEXT).pack(side="right", padx=(0, 6))

        status = ctk.CTkFrame(body, fg_color="transparent")
        status.grid(row=2, column=0, sticky="ew", pady=(10, 0), padx=4)
        self.toast_label = ctk.CTkLabel(status, text="", font=t.FONT_BODY, text_color=t.SUCCESS_TEXT, anchor="w")
        self.toast_label.pack(fill="x")
        self.after(0, self._update_controls)

        self.summary_label = ctk.CTkLabel(status, text="", font=t.FONT_BODY, text_color=t.MUTED_TEXT,
                                          anchor="w", cursor="hand2")
        self.summary_label.pack(fill="x")
        self.summary_label.bind("<Button-1>", lambda _e: app.show("queue"))

        self.edit_menu = self.theme.menu(tk.Menu(self, tearoff=0))
        self.edit_menu.add_command(label="貼上", command=self._paste)
        self.edit_menu.add_command(label="剪下", command=self._cut)
        self.edit_menu.add_command(label="全選", command=self._select_all)
        self.edit_menu.add_command(label="如何取得網址", command=lambda: app.open_url(
            "https://seanhsu324.github.io/Downloader/#get-url"))

        self._on_media_change(self.media_button.get(), save=False)

    def on_show(self):
        self.url_box.focus_set()
        self._show_folder()
        self.subtitles_var.set(self.settings.get("subtitles"))
        self.check_clipboard()
        self.update_queue_summary()

    @property
    def media(self) -> str:
        return "mp3" if self.media_button.get() == MEDIA_LABELS["mp3"] else "mp4"

    def update_queue_summary(self):
        active = self.app.queue.active
        if active:
            running = sum(1 for i in active if i.state == "running")
            self.summary_label.configure(text=f"目前有 {running} 個下載進行中、{len(active) - running} 個等待中　→ 查看下載清單")
        else:
            self.summary_label.configure(text="")

    def set_url(self, url):
        """拖曳或外部帶入網址。"""
        self._last_clipboard = url
        self.url_var.set(url)
        self.url_box.icursor(tk.END)
        self.url_box.focus_set()

    # --- 剪貼簿 ---

    def check_clipboard(self):
        """剪貼簿有新的影片網址、且輸入框是空的時，自動帶入。"""
        if not self.settings.get_bool("clipboard_watch") or self.url_var.get().strip():
            return
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return
        if text != self._last_clipboard and engine.is_video_page_url(text):
            self.set_url(text)

    # --- 預覽 ---

    def _on_preview_resize(self, event):
        try:
            scale = self._get_widget_scaling()
        except Exception:
            scale = 1.0
        width = max(200, event.width / scale - THUMB_SIZE[0] - 60)
        self.title_label.configure(wraplength=width)
        self.meta_label.configure(wraplength=width)

    def _schedule_preview(self):
        if self._preview_after:
            self.after_cancel(self._preview_after)
        self._preview_after = self.after(PREVIEW_DELAY_MS, self._start_preview)

    def _reset_preview(self, title="", meta=""):
        self.info = None
        self._thumb_image = None
        self.thumb_label.configure(image=self._placeholder_image)
        self.title_label.configure(text=title)
        self.meta_label.configure(text=meta)
        self.thumb_label.grid_remove()        # 錯誤、讀取中：只顯示文字
        if title:
            self.preview.grid()
        else:
            self.preview.grid_remove()
        self.quality_menu.configure(values=list(config.VIDEO_QUALITY_FORMATS))
        self._update_controls()

    def _start_preview(self):
        self._preview_after = None
        url = self.url_var.get().strip()
        self._preview_token += 1
        token = self._preview_token
        if not url:
            self._reset_preview()
            return
        if not engine.is_web_url(url):
            self._reset_preview("無法辨識的網址", "請貼上完整的影片網址（http 或 https 開頭）")
            return
        self._reset_preview("讀取影片資訊中…")

        def worker():
            try:
                info = info_api.fetch_info(url)
            except info_api.InfoError as error:
                self.app.call_in_ui(self._show_preview_error, token, str(error))
                return
            image = None
            if info.thumbnail:
                try:
                    response = requests.get(info.thumbnail, timeout=10)
                    response.raise_for_status()
                    image = _cover(Image.open(io.BytesIO(response.content)).convert("RGB"), THUMB_SIZE)
                except Exception:
                    image = None
            self.app.call_in_ui(self._show_preview, token, info, image)

        threading.Thread(target=worker, daemon=True).start()

    def _show_preview(self, token, info, image):
        if token != self._preview_token:
            return   # 使用者已經換了網址
        self.info = info
        self.thumb_label.grid()
        if image is not None:
            self._thumb_image = ctk.CTkImage(image, size=THUMB_SIZE)
            self.thumb_label.configure(image=self._thumb_image)
        self.title_label.configure(text=info.title or info.url)

        lines = []
        source = "　·　".join(x for x in (info.uploader, info.site) if x)      # 其他網站：標示是哪個網站
        if source:
            lines.append(source)
        if info.kind == engine.KIND_VIDEO:
            details = []
            if info.is_live:
                details.append("直播中（會一直錄到直播結束）")
            elif info.duration:
                details.append(f"長度 {info_api.format_duration(info.duration)}")
            if info.heights:
                details.append(f"最高 {info.heights[-1]}p")
                labels = ["最高畫質"] + [label for label in config.VIDEO_QUALITY_FORMATS
                                       if label != "最高畫質" and int(label[:-1]) <= info.heights[-1]]
                self.quality_menu.configure(values=labels)
            if details:
                lines.append("　·　".join(details))
        elif info.kind == engine.KIND_PLAYLIST:
            unknown = "播放清單 · 100 部以上" if info.site else "播放清單"
            lines.append(f"播放清單 · 共 {info.entry_count} 部" if info.entry_count else unknown)
        else:
            lines.append("頻道 · 將下載所有影片")
        self.meta_label.configure(text="\n".join(lines))
        self._update_controls()

    def _show_preview_error(self, token, message):
        if token != self._preview_token:
            return
        title, detail = explain_error(message)
        self._reset_preview(f"⚠ {title}", detail)

    # --- 選項 ---

    def _on_media_change(self, label, save=True):
        media = "mp3" if label == MEDIA_LABELS["mp3"] else "mp4"
        self.subtitles_box.configure(state="normal" if media == "mp4" else "disabled")
        if hasattr(self, "hero"):
            pass
        if save:
            self.settings.set("last_media", media)
        if hasattr(self, "add_button"):
            self._update_controls()

    def _update_controls(self):
        """依目前狀態切換「加入下載」與畫質選單：沒有可用的網址時呈現停用的中性灰。"""
        text = self.url_var.get()
        if text:
            self.hint_label.place_forget()
        else:
            self.hint_label.place(in_=self.url_box, x=10, rely=0.5, anchor="w")
        url_ok = engine.is_web_url(text)
        mp4 = self.media_button.get() != MEDIA_LABELS["mp3"]
        self.theme.set_enabled(self.add_button, url_ok)
        self.theme.set_enabled(self.quality_menu, url_ok and mp4)

    def _on_quality_change(self, label):
        self.settings.set("mp4", config.VIDEO_QUALITY_FORMATS.get(label, config.VIDEO_QUALITY_FORMATS["最高畫質"]))

    def _show_folder(self):
        folder = self.settings.download_folder
        short = folder if len(folder) <= 44 else folder[:14] + "…" + folder[-28:]
        self.folder_button.configure(text=f"{short}  ⌄")

    def _choose_folder(self):
        folder = filedialog.askdirectory(title="選擇下載位置", initialdir=self.settings.download_folder)
        if folder:
            self.settings.set("download_folder", folder)
            self._show_folder()

    # --- 輸入框 ---

    def _show_edit_menu(self, event):
        self.edit_menu.post(event.x_root, event.y_root)
        return "break"

    def _paste_replace(self):
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return
        self.set_url(text)

    def _paste(self):
        try:
            self.url_box.insert(tk.INSERT, self.clipboard_get())
        except tk.TclError:
            pass

    def _cut(self):
        try:
            self.clipboard_clear()
            self.clipboard_append(self.url_box.selection_get())
            self.url_box.delete("sel.first", "sel.last")
        except tk.TclError:
            pass

    def _select_all(self):
        self.url_box.select_range(0, tk.END)
        self.url_box.icursor(tk.END)

    def _toast(self, text):
        self.toast_label.configure(text=text)
        self.after(3500, lambda: self.toast_label.configure(text="") if self.toast_label.cget("text") == text else None)

    # --- 加入下載 ---

    def add_to_queue(self):
        media = self.media
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("提示", "請輸入網址")
            return
        if not os.path.isfile(config.YT_DLP_PATH) or not os.path.isfile(config.FFMPEG_PATH):
            if not tools_ready.is_set():
                messagebox.showinfo("請稍候", "下載工具正在安裝或更新中，完成後即可下載。")
            else:
                missing = config.YT_DLP_PATH if not os.path.isfile(config.YT_DLP_PATH) else config.FFMPEG_PATH
                messagebox.showerror("缺少工具", f"找不到下載工具：\n{missing}\n\n請重新啟動程式讓它自動下載。")
            return

        folder = self.settings.download_folder
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as error:
            messagebox.showerror("錯誤", f"無法建立下載資料夾：\n{folder}\n\n{error}")
            return

        info = self.info if self.info and self.info.url == engine.classify_url(url)[1] else None
        request = engine.DownloadRequest(
            url=url, media=media, folder=folder,
            video_format=self.settings.video_format,
            use_oauth=self.settings.get_bool("oauth_check_button"),
            subtitles=media == "mp4" and self.settings.get_bool("subtitles"),
            title=info.title if info else "",
        )
        if info and info.site:
            request.apply_info(info)
        if self.app.queue.find_active_url(request.url):
            messagebox.showinfo("提示", "這個網址已經在下載清單中了。")
            return
        if request.kind == engine.KIND_CHANNEL and self.settings.get_bool("check_button"):
            if not messagebox.askyesno(
                "操作確認",
                "輸入的是頻道網址，確定要下載整個頻道嗎？\n這可能會花費很長的時間。\n"
                "（如不想看到此訊息，可在設定中關閉此提示）",
            ):
                return
        if request.use_oauth and request.is_youtube:
            from modules import oauth  # type: ignore
            oauth.prepare(self.app)

        self.app.queue.add(request)
        self._last_clipboard = url
        self.url_var.set("")
        name = request.title or url
        self._toast(f"✓ 已加入：{name if len(name) <= 36 else name[:35] + '…'}")


def _cover(image, size):
    """裁切成指定比例後縮放（類似 CSS object-fit: cover）。"""
    target_w, target_h = size
    ratio = max(target_w / image.width, target_h / image.height)
    resized = image.resize((max(1, int(image.width * ratio)), max(1, int(image.height * ratio))))
    left = (resized.width - target_w) // 2
    top = (resized.height - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))
