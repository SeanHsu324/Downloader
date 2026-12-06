'''其他工具：Word ⇄ PDF、擷取音訊、轉成相容格式（H.264 MP4）。

每張卡片都支援：點虛線框選擇檔案（右鍵可選資料夾）、把檔案拖進卡片、進度條、取消、完成後開啟資料夾。
轉換結果存放在原檔案旁邊，檔名重複時自動加上編號，不會覆蓋任何檔案。
'''

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from modules import config  # type: ignore
from modules import media_convert  # type: ignore
from modules import word as word_engine  # type: ignore
from ui import theme as t
from ui.glass import GlassButton, GlassSegmented
from ui.widgets import Card, Page, icon_button

try:
    from tkinterdnd2 import DND_FILES
except Exception:
    DND_FILES = None

_EXT_PATTERN = lambda exts: " ".join(f"*{e}" for e in exts)  # noqa: E731


class ToolCard(Card):
    """通用工具卡片。子類別提供 extensions、build_options()、convert_batch()、cancel_batch()。"""

    title_text = ""
    description = ""
    extensions = ()
    filetype_label = ""
    start_text = "開始轉換"

    def __init__(self, master, page):
        super().__init__(master, title=self.title_text)
        self.page = page
        self.app = page.app
        self.files = []
        self.outputs = []
        self.running = False

        self.description_label = ctk.CTkLabel(self, text=self.description, font=t.FONT_SMALL,
                                              text_color=t.MUTED_TEXT, anchor="w", justify="left")
        self.description_label.pack(fill="x", padx=20)

        # 選擇檔案：點一下虛線框；右鍵可以選資料夾或清除；也可以直接把檔案拖進來
        self.drop_frame = ctk.CTkFrame(self, fg_color=t.ROW_BG, corner_radius=16, border_width=1,
                                       border_color=t.INPUT_BORDER, height=64, cursor="hand2")
        self.drop_frame.pack(fill="x", padx=20, pady=(12, 4))
        self.drop_frame.grid_columnconfigure(0, weight=1)
        self.drop_area = ctk.CTkLabel(self.drop_frame, text="", font=t.FONT_BODY, anchor="w", justify="left",
                                      height=40, cursor="hand2")
        self.drop_area.grid(row=0, column=0, sticky="ew", padx=(16, 8), pady=12)
        self.clear_button = icon_button(self.drop_frame, page.theme, t.Icon.CLOSE, self.clear, "清除選擇的檔案",
                                        size=30, accent=False)
        self.clear_button.configure(fg_color="transparent", hover_color=t.ROW_HOVER)
        self.zone_menu = page.theme.menu(tk.Menu(self, tearoff=0))
        self.zone_menu.add_command(label="  選擇檔案…  ", command=self.browse_files)
        self.zone_menu.add_command(label="  選擇資料夾…  ", command=self.browse_folder)
        self.zone_menu.add_separator()
        self.zone_menu.add_command(label="  清除  ", command=self.clear)
        for widget in (self.drop_frame, self.drop_area):
            widget.bind("<Button-1>", lambda _e: None if self.running else self.browse_files())
            widget.bind("<Button-3>", lambda e: None if self.running else self.zone_menu.post(e.x_root, e.y_root))

        self.options = ctk.CTkFrame(self, fg_color="transparent", width=0, height=0)
        self.options.pack(fill="x", padx=20, pady=(10, 0))
        self.build_options(self.options)

        self.progress = page.theme.progress(ctk.CTkProgressBar(self, height=8))
        self.progress.set(0)
        self.status = ctk.CTkLabel(self, text="", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w")

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(side="bottom", fill="x", padx=20, pady=(12, 18))
        self.open_button = icon_button(actions, page.theme, None, self.open_output_folder, text="開啟資料夾",
                                       size=40, accent=False)
        self.start_button = page.theme.button(GlassButton(
            actions, text=self.start_text, height=42, font=t.FONT_BUTTON,
            command=self._on_start_button))
        self.start_button.pack(side="left", fill="x", expand=True)

        self.bind("<Configure>", self._on_resize)
        self._setup_drop()
        self._refresh()

    # --- 子類別實作 ---

    def build_options(self, frame):
        pass

    def convert_batch(self, files, on_item, on_progress):
        """背景執行緒呼叫，回傳 (成功清單, 失敗清單[(路徑, 錯誤)])。"""
        raise NotImplementedError

    def cancel_batch(self):
        pass

    def find_in_folder(self, folder):
        return media_convert.find_media_files(folder, self.extensions)

    # --- 選擇檔案 ---

    def browse_files(self):
        paths = filedialog.askopenfilenames(
            title="選擇檔案", parent=self,
            filetypes=[(self.filetype_label, _EXT_PATTERN(self.extensions)), ("所有檔案", "*.*")])
        if paths:
            self.add_files(paths)

    def browse_folder(self):
        folder = filedialog.askdirectory(title="選擇資料夾", parent=self)
        if folder:
            found = self.find_in_folder(folder)
            if not found:
                messagebox.showinfo("沒有檔案", f"資料夾中沒有{self.filetype_label}。", parent=self)
            self.add_files(found)

    def add_files(self, paths):
        if self.running:
            return
        skipped = 0
        for path in paths:
            if os.path.isdir(path):
                candidates = self.find_in_folder(path)
            else:
                candidates = [path]
            for candidate in candidates:
                if os.path.splitext(candidate)[1].lower() not in self.extensions:
                    skipped += 1
                elif candidate not in self.files:
                    self.files.append(candidate)
        self.outputs = []
        self._refresh(f"略過 {skipped} 個不支援的檔案" if skipped else "")

    def clear(self):
        if not self.running:
            self.files, self.outputs = [], []
            self._refresh()

    # --- 拖曳 ---

    def _setup_drop(self):
        if DND_FILES is None or not self.app.dnd_enabled:
            return
        for widget in (self, self.drop_frame, self.drop_area):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                return

    def _on_drop(self, event):
        self.add_files(self.tk.splitlist(event.data))
        return event.action

    # --- 執行 ---

    def _on_start_button(self):
        if self.running:
            self.start_button.configure(state="disabled", text="取消中…")
            self.cancel_batch()
            return
        if not self.files:
            return
        self.running = True
        self.outputs = []
        files = list(self.files)
        self._refresh()
        self.progress.set(0)

        state = {"index": 1, "total": len(files)}

        def on_item(index, total, path):
            state["index"] = index
            self.app.call_in_ui(self._show_progress, index, total, os.path.basename(path), 0.0)

        def on_progress(fraction):
            self.app.call_in_ui(self._show_progress, state["index"], state["total"], None, fraction)

        def worker():
            try:
                succeeded, failed = self.convert_batch(files, on_item, on_progress)
                error = None
            except Exception as exc:          # 例如找不到 FFmpeg
                succeeded, failed, error = [], [], str(exc)
            self.app.call_in_ui(self._finish, files, succeeded, failed, error)

        threading.Thread(target=worker, daemon=True).start()

    def _show_progress(self, index, total, name, fraction):
        if not self.running:
            return
        self.progress.set(((index - 1) + fraction) / total)
        percent = f"  {fraction * 100:.0f}%" if fraction else ""
        if name is not None:
            self._current_name = name
        self.status.configure(text=f"({index}/{total}) {getattr(self, '_current_name', '')}{percent}")

    def _finish(self, files, succeeded, failed, error):
        self.running = False
        self.outputs = succeeded
        done = len(succeeded) + len(failed)
        if error:
            summary = f"無法開始：{error}"
        elif done < len(files):
            summary = f"已取消：完成 {len(succeeded)} 個，未處理 {len(files) - done} 個"
        else:
            summary = f"完成：成功 {len(succeeded)} 個" + (f"，失敗 {len(failed)} 個" if failed else "")
            self.files = [f for f, _ in failed]    # 失敗的留著，方便重試
        self.progress.set(1 if succeeded and done == len(files) else self.progress.get())
        self._refresh(summary)
        if error:
            messagebox.showerror("錯誤", error, parent=self)
        elif failed:
            lines = "\n".join(f"• {os.path.basename(p)}：{e}" for p, e in failed[:5])
            more = f"\n…另外 {len(failed) - 5} 個" if len(failed) > 5 else ""
            messagebox.showwarning("轉換完成", f"成功 {len(succeeded)} 個，失敗 {len(failed)} 個：\n\n{lines}{more}",
                                   parent=self)

    def open_output_folder(self):
        target = (self.outputs or self.files or [None])[0]
        if target and os.path.isdir(os.path.dirname(target)):
            os.startfile(os.path.dirname(target))

    # --- 顯示 ---

    def _on_resize(self, event):
        # event.width 是實際像素，wraplength 會再被 CTk 乘上縮放比例，所以先換回邏輯尺寸
        try:
            scale = self._get_widget_scaling()
        except Exception:
            scale = 1.0
        width = event.width / scale
        self.drop_area.configure(wraplength=max(160, width - 110))
        self.description_label.configure(wraplength=max(160, width - 60))

    def _refresh(self, status_text=""):
        if self.running:
            self.drop_area.configure(text=f"處理中：共 {len(self.files)} 個檔案", text_color=t.NAV_TEXT)
        elif not self.files:
            hint = "點一下選擇檔案，或拖曳到這裡" if DND_FILES and self.app.dnd_enabled \
                else "點一下選擇檔案（右鍵可選資料夾）"
            self.drop_area.configure(text=hint, text_color=t.MUTED_TEXT)
        else:
            names = "、".join(os.path.basename(f) for f in self.files[:3])
            more = f" 等 {len(self.files)} 個檔案" if len(self.files) > 3 else ""
            self.drop_area.configure(text=f"{len(self.files)} 個檔案：{names}{more}" if more
                                     else f"{len(self.files)} 個檔案：{names}", text_color=t.NAV_TEXT)

        if self.files and not self.running:
            self.clear_button.grid(row=0, column=1, padx=(0, 12))
        else:
            self.clear_button.grid_remove()
        for widget in self.options.winfo_children():
            if isinstance(widget, (GlassSegmented, ctk.CTkOptionMenu)):
                widget.configure(state="disabled" if self.running else "normal")

        # 還沒選檔案時「開始轉換」是停用的中性灰，選好後才用主題色
        self.start_button.configure(text="取消" if self.running else self.start_text)
        self.page.theme.set_enabled(self.start_button, self.running or bool(self.files))

        # 進度條只在轉換中 / 剛完成時顯示；其他提示只顯示文字
        self.progress.pack_forget()
        self.status.pack_forget()
        if self.running or self.outputs:
            self.progress.pack(fill="x", padx=20, pady=(12, 2), before=self.start_button.master)
        if self.running or status_text:
            self.status.pack(fill="x", padx=20, pady=(8 if not (self.running or self.outputs) else 0, 0),
                             before=self.start_button.master)
            if status_text:
                self.status.configure(text=status_text)

        if self.outputs and not self.running:
            self.open_button.pack(side="right", padx=(8, 0))
        else:
            self.open_button.pack_forget()

    def _option(self, frame, label, values, default, column, row=0):
        ctk.CTkLabel(frame, text=label, font=t.FONT_SMALL, text_color=t.MUTED_TEXT).grid(
            row=row, column=column, sticky="w", padx=(0 if column == 0 else 14, 8), pady=(0 if row == 0 else 8, 0))
        button = self.page.theme.segmented(GlassSegmented(frame, values=list(values), font=t.FONT_SMALL,
                                                                  height=30))
        button.set(default)
        button.grid(row=row, column=column + 1, sticky="w", pady=(0 if row == 0 else 8, 0))
        return button


class WordCard(ToolCard):
    title_text = "Word ⇄ PDF"
    description = "PDF 轉成 Word（.docx），Word 轉成 PDF（需要安裝 Microsoft Word）。"
    extensions = word_engine.SUPPORTED_EXTENSIONS
    filetype_label = "PDF 或 Word 檔"

    def find_in_folder(self, folder):
        return word_engine.find_convertible_files(folder)

    def convert_batch(self, files, on_item, on_progress):
        self._stop = False
        return word_engine.convert_many(files, on_item=on_item, should_stop=lambda: self._stop)

    def cancel_batch(self):
        self._stop = True     # 目前這個檔案轉完後停止


class AudioCard(ToolCard):
    title_text = "擷取音訊"
    description = "從影片或音訊檔取出聲音，存成 MP3 / M4A / WAV。"
    extensions = media_convert.MEDIA_EXTENSIONS
    filetype_label = "影片或音訊檔"

    def build_options(self, frame):
        self.format_button = self._option(frame, "格式", media_convert.AUDIO_FORMATS, "MP3", 0)
        self.bitrate_button = self._option(frame, "音質", media_convert.AUDIO_BITRATES, "192k", 0, row=1)
        self.format_button.configure(command=self._on_format)

    def _on_format(self, value):
        uses_bitrate = media_convert.AUDIO_FORMATS[value][2]
        self.bitrate_button.configure(state="normal" if uses_bitrate else "disabled")

    def convert_batch(self, files, on_item, on_progress):
        fmt, bitrate = self.format_button.get(), self.bitrate_button.get()
        self.converter = media_convert.Converter(config.FFMPEG_PATH)
        return self.converter.run_many(
            files, lambda path, progress: self.converter.extract_audio(path, fmt, bitrate, progress),
            on_item=on_item, on_progress=on_progress)

    def cancel_batch(self):
        if getattr(self, "converter", None):
            self.converter.cancel()

    def _refresh(self, status_text=""):
        super()._refresh(status_text)
        if not self.running and hasattr(self, "format_button"):
            self._on_format(self.format_button.get())


class VideoCard(ToolCard):
    title_text = "轉成相容格式（H.264 MP4）"
    description = ("最高畫質下載的 4K / 2K 影片是 VP9 或 AV1 格式，舊電腦、電視、部分手機與剪輯軟體無法播放。\n"
                   "轉成 H.264 後幾乎所有裝置都能播放；也可以順便縮小尺寸。輸出檔名加上 _h264。")
    extensions = media_convert.VIDEO_EXTENSIONS
    filetype_label = "影片檔"

    def build_options(self, frame):
        self.size_button = self._option(frame, "尺寸", media_convert.VIDEO_SIZES, "原尺寸", 0)
        ctk.CTkLabel(frame, text="4K 轉檔需要較長時間", font=t.FONT_SMALL, text_color=t.MUTED_TEXT).grid(
            row=0, column=2, sticky="w", padx=(14, 0))

    def convert_batch(self, files, on_item, on_progress):
        size = self.size_button.get()
        self.converter = media_convert.Converter(config.FFMPEG_PATH)
        return self.converter.run_many(
            files, lambda path, progress: self.converter.to_h264(path, size, progress),
            on_item=on_item, on_progress=on_progress)

    def cancel_batch(self):
        if getattr(self, "converter", None):
            self.converter.cancel()


class ToolsPage(Page):
    title = "其他工具"
    subtitle = "轉換結果會存放在原檔案旁邊，不會覆蓋任何檔案"

    def __init__(self, app):
        super().__init__(app)
        scroll = ctk.CTkScrollableFrame(self.body, fg_color="transparent")
        scroll.pack(fill="both", expand=True)
        scroll.grid_columnconfigure((0, 1), weight=1, uniform="cards")

        self.word_card = WordCard(scroll, self)
        self.word_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
        self.audio_card = AudioCard(scroll, self)
        self.audio_card.grid(row=0, column=1, sticky="nsew", padx=(6, 6), pady=(0, 12))
        self.video_card = VideoCard(scroll, self)
        self.video_card.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=(0, 6))

    @property
    def busy(self):
        return any(card.running for card in (self.word_card, self.audio_card, self.video_card))

    def progress_summary(self):
        """靈動島用：(工具名稱, 狀態文字, 進度 0~1)；沒有在轉換時回傳 None。"""
        for card in (self.word_card, self.audio_card, self.video_card):
            if card.running:
                return card.title_text, card.status.cget("text"), card.progress.get()
        return None

    def cancel_all(self):
        for card in (self.word_card, self.audio_card, self.video_card):
            if card.running:
                card.cancel_batch()
