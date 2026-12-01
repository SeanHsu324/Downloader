'''音樂播放：控制器（播放器 + 佇列）、底部播放列、播放元件安裝視窗。'''

import os
import threading

import customtkinter as ctk

from modules import music, player, stream_cache  # type: ignore
from modules.log import logger  # type: ignore
from ui import dialogs
from ui import theme as t
from ui.widgets import ToolTip

POLL_MS = 300


def log(message):
    logger.write_log(f"[music] {message}")


class MusicController:
    """全程式只有一個：持有音樂庫、播放佇列與 libmpv 播放器。

    介面元件用 add_listener() 註冊，播放狀態改變時會被呼叫（主執行緒）。
    """

    def __init__(self, app):
        self.app = app
        self.library = music.MusicLibrary()
        self.queue = music.PlayQueue()
        self.queue.shuffle = bool(self.library.prefs.get("shuffle"))
        self.queue.repeat = self.library.prefs.get("repeat", music.REPEAT_OFF)
        self.player = None
        self.cache = stream_cache.StreamCache()
        self.loading = None             # 正在緩存、準備播放的網址
        self.load_error = ""
        self._listeners = []
        self._poll_id = None
        self._installing = False

    # --- 事件 ---

    def add_listener(self, callback):
        self._listeners.append(callback)

    def _notify(self):
        for callback in self._listeners:
            try:
                callback()
            except Exception as error:
                log(f"更新播放狀態失敗: {error}")

    # --- 播放器 ---

    def ensure_installed(self, then):
        """播放元件已安裝時執行 then()；否則詢問並安裝，裝好後再執行（音樂與影院共用）。"""
        if player.is_installed():
            then()
            return
        if self._installing:
            return
        if not dialogs.confirm(
                self.app, "需要播放元件",
                "第一次播放需要下載播放元件 libmpv（約 30 MB），之後就不用再下載。", "下載"):
            return
        InstallDialog(self.app, lambda ok: then() if ok else None)

    def _ensure_player(self, then):
        """音樂播放器可用時執行 then()。"""
        if self.player is not None:
            then()
            return
        if not player.is_installed():
            self.ensure_installed(lambda: self._ensure_player(then))
            return
        try:
            self.player = player.Player(on_end=lambda path, reason: self.app.call_in_ui(self._on_end, path, reason))
            self.player.volume = self.library.prefs.get("volume", 80)
        except Exception as error:
            log(f"無法啟動播放器: {error}")
            dialogs.info(self.app, "無法播放", f"播放元件無法啟動：\n{error}")
            return
        then()

    def play_list(self, paths, index=0, source=""):
        paths = list(paths)
        if not paths:
            return

        def start():
            self.queue.set(paths, index, source)
            self._play_current()
        self._ensure_player(start)

    def _play_current(self, skipped=0):
        path = self.queue.current
        if path is None:
            self.stop()
            return
        if music.is_url(path):
            self._play_url(path, skipped)
            return
        self.loading = None
        if not os.path.isfile(path):
            log(f"檔案不存在，略過: {path}")
            if skipped < len(self.queue.items) and self.queue.next() is not None:
                self._play_current(skipped + 1)
            else:
                self.stop()
            return
        try:
            self.player.play(path)
        except Exception as error:
            log(f"播放失敗 {path}: {error}")
        self._start_polling()
        self._notify()
        self._prefetch_next()

    # --- 直接播放（網址）：先存到緩存再播放，下一首也是網址時預先緩存 ---

    def _play_url(self, url, skipped=0):
        cached = self.cache.get(url)
        if cached:
            self.loading = None
            try:
                self.player.play(cached)
                self.player.path = url          # 對外仍以網址表示這首歌
            except Exception as error:
                log(f"播放失敗 {url}: {error}")
            self._start_polling()
            self._notify()
            self._prefetch_next()
            return
        if self.player.path:
            self.player.stop()
        self.loading, self.load_error = url, ""
        self._notify()
        self.cache.fetch(url, lambda path, error: self.app.call_in_ui(self._url_ready, url, path, error, skipped))
        self._watch_partial(url)

    def _watch_partial(self, url):
        """邊存邊播：緩存檔存到一小段就開始播放（mpv 的 appending:// 會等後面的資料）。"""
        if self.loading != url or self.queue.current != url or self.player is None:
            return
        partial = self.cache.partial(url)
        if partial is None:
            self.app.after(250, lambda: self._watch_partial(url))
            return
        self.loading = None
        try:
            self.player.play("appending://" + partial)
            self.player.path = url
        except Exception as error:
            log(f"播放失敗 {url}: {error}")
        self._start_polling()
        self._notify()

    def _url_ready(self, url, path, error, skipped):
        if path and self.player is not None and self.player.path == url:
            self._prefetch_next()               # 邊存邊播中，這首已經存完：預先緩存下一首
            return
        if self.loading != url or self.queue.current != url:
            return                              # 已經換到別首
        if path:
            self._play_url(url, skipped)
            return
        self.loading = None
        self.load_error = error or "無法取得聲音"
        log(f"無法播放網址，略過: {url}（{self.load_error}）")
        if skipped + 1 < len(self.queue.items) and self.queue.next() is not None:
            self._play_current(skipped + 1)
        else:
            self.stop()

    def add_urls(self, url, on_done):
        """讀取網址資訊（播放清單會展開）並加入「直接播放」；on_done(加入的網址, 錯誤) 在主執行緒呼叫。"""
        def worker():
            try:
                items = stream_cache.resolve(url)
                if not items:
                    raise RuntimeError("這個網址沒有可播放的影片")
            except Exception as error:
                log(f"無法讀取網址 {url}: {error}")
                self.app.call_in_ui(on_done, [], str(error))
                return
            self.app.call_in_ui(lambda: on_done(self.library.add_streams(items) or [i["url"] for i in items], None))
        threading.Thread(target=worker, name="ResolveUrl", daemon=True).start()

    def _prefetch_next(self):
        upcoming = self.queue.peek_next()
        if upcoming and music.is_url(upcoming):
            self.cache.prefetch(upcoming)

    def _on_end(self, path, reason):
        if self.player is None or path != self.player.path:
            return
        if reason == "error":
            log(f"無法播放: {path}")
        if self.queue.next(auto=True) is None:
            self.stop()
        else:
            self._play_current()

    def toggle_pause(self):
        if self.player is None or not self.player.path:
            if self.queue.items:
                self._ensure_player(self._play_current)
            return
        self.player.toggle_pause()
        self._start_polling()
        self._notify()

    def next(self):
        if self.player is not None and self.queue.next() is not None:
            self._play_current()

    def previous(self):
        if self.player is None:
            return
        # 播放超過 3 秒時，「上一首」先回到開頭
        if self.player.position > 3:
            self.player.seek(0)
        elif self.queue.previous() is not None:
            self._play_current()

    def stop(self):
        self.loading = None
        if self.player is not None:
            self.player.stop()
        self._notify()

    def seek(self, seconds):
        if self.player is not None:
            self.player.seek(seconds)

    def set_volume(self, value):
        self.library.prefs["volume"] = int(value)
        if self.player is not None:
            self.player.volume = value

    def save_prefs(self):
        self.library.save()

    def toggle_shuffle(self):
        self.queue.set_shuffle(not self.queue.shuffle)
        self.library.prefs["shuffle"] = self.queue.shuffle
        self.library.save()
        self._notify()

    def cycle_repeat(self):
        self.library.prefs["repeat"] = self.queue.cycle_repeat()
        self.library.save()
        self._notify()

    # --- 狀態 ---

    @property
    def current(self):
        """正在播放（或暫停中）的歌曲；沒有時回傳 None。"""
        if self.player is not None and self.player.path:
            return self.library.track(self.player.path)
        if self.loading:
            return self.library.track(self.loading)
        return None

    def play_stream(self, url, title="", artist=""):
        """加入「直接播放」並播放這個網址的聲音（剪貼簿等處使用）。"""
        if not self.library.meta.get(url):
            self.library.add_streams([{"url": url, "title": title, "artist": artist}])
            if not title:
                self.add_urls(url, lambda _added, _error: self._notify())
        elif url not in self.library.streams:
            self.library.streams.insert(0, url)
            self.library.save()
        self.play_list(list(self.library.streams), self.library.streams.index(url), "直接播放")

    @property
    def playing(self):
        return self.player is not None and bool(self.player.path) and not self.player.paused

    def position(self):
        if self.player is None or not self.player.path:
            return 0.0, 0.0
        duration = self.player.duration
        if duration:
            self.library.remember_duration(self.player.path, duration)
        elif music.is_url(self.player.path):
            duration = (self.library.meta.get(self.player.path) or {}).get("duration") or 0.0
        return self.player.position, duration

    def _start_polling(self):
        if self._poll_id is None:
            self._poll_id = self.app.after(POLL_MS, self._poll)

    def _poll(self):
        self._poll_id = None
        self._notify()
        if self.player is not None and self.player.path:
            self._poll_id = self.app.after(POLL_MS, self._poll)

    def cleanup_cache(self):
        """定期呼叫：刪除太久沒播放的緩存（正在播放與下一首除外）。"""
        keep = {p for p in (self.queue.current, self.queue.peek_next(), self.loading) if p}
        self.cache.cleanup(keep=keep)

    def close(self):
        if self._poll_id is not None:
            self.app.after_cancel(self._poll_id)
            self._poll_id = None
        self.library.save()
        if self.player is not None:
            self.player.close()
            self.player = None
        self.cache.clear()                  # 關閉程式時清除直接播放的緩存


class InstallDialog(ctk.CTkToplevel):
    """下載播放元件的進度視窗；完成後呼叫 on_done(成功與否)。"""

    def __init__(self, app, on_done):
        super().__init__(app)
        self.app = app
        self.on_done = on_done
        self.title("下載播放元件")
        self.geometry(f"380x130+{app.winfo_rootx() + 120}+{app.winfo_rooty() + 120}")
        self.resizable(False, False)
        self.transient(app)
        self.protocol("WM_DELETE_WINDOW", lambda: None)     # 下載中不能關閉
        self.status = ctk.CTkLabel(self, text="準備中…", font=t.FONT_BODY)
        self.status.pack(pady=(22, 10))
        self.bar = app.theme.progress(ctk.CTkProgressBar(self, width=320, height=10))
        self.bar.set(0)
        self.bar.pack()
        app.music._installing = True
        player.install_async(
            on_status=lambda text: app.call_in_ui(self.status.configure, text=text),
            on_progress=lambda value: app.call_in_ui(self.bar.set, value),
            on_done=lambda error: app.call_in_ui(self._finish, error),
        )

    def _finish(self, error):
        self.app.music._installing = False
        self.destroy()
        if error is not None:
            dialogs.info(self.app, "下載失敗", f"無法下載播放元件，請檢查網路後再試一次。\n\n{error}")
        self.on_done(error is None)


class PlayerBar(ctk.CTkFrame):
    """音樂頁底部的播放列：在音樂頁、而且有歌曲時才出現（其他頁由靈動島控制）。"""

    HEIGHT = 68

    def __init__(self, app):
        # 與歌單、歌曲列表同一層的卡片：同樣的底色、圓角與左右邊距
        super().__init__(app, height=self.HEIGHT, corner_radius=12, fg_color=t.CARD_BG)
        self.app = app
        self.controller = app.music
        self._dragging = False
        self._shown = False
        self.grid_propagate(False)
        self.grid_columnconfigure(1, weight=1)

        # 左：歌名
        info = ctk.CTkFrame(self, fg_color="transparent", width=230, height=self.HEIGHT)
        info.grid(row=0, column=0, sticky="nsw", padx=(18, 8))
        info.pack_propagate(False)
        self.title_label = ctk.CTkLabel(info, text="", font=t.FONT_H2, anchor="w", cursor="hand2")
        self.title_label.pack(fill="x", pady=(13, 0))
        self.title_label.bind("<Button-1>", lambda _e: app.show("music"))
        self.sub_label = ctk.CTkLabel(info, text="", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w")
        self.sub_label.pack(fill="x")

        # 中：控制 + 進度
        center = ctk.CTkFrame(self, fg_color="transparent")
        center.grid(row=0, column=1, sticky="ew", padx=8)
        center.grid_columnconfigure(1, weight=1)
        buttons = ctk.CTkFrame(center, fg_color="transparent")
        buttons.grid(row=0, column=0, columnspan=3, pady=(6, 0))
        self.shuffle_button = self._icon(buttons, t.Icon.SHUFFLE, self.controller.toggle_shuffle, "隨機播放")
        self._icon(buttons, t.Icon.PREVIOUS, self.controller.previous, "上一首")
        self.play_button = self._icon(buttons, t.Icon.PLAY, self.controller.toggle_pause, None, size=36, accent=True)
        self._icon(buttons, t.Icon.NEXT, self.controller.next, "下一首")
        self.repeat_button = self._icon(buttons, t.Icon.REPEAT_ALL, self.controller.cycle_repeat,
                                        lambda: {"off": "重複：關閉", "all": "重複：全部", "one": "重複：單曲"}[
                                            self.controller.queue.repeat])
        self.time_label = ctk.CTkLabel(center, text="0:00", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, width=44)
        self.time_label.grid(row=1, column=0)
        self.slider = ctk.CTkSlider(center, from_=0, to=1, height=14, command=self._on_slide)
        self.slider.set(0)
        self.slider.grid(row=1, column=1, sticky="ew", padx=4)
        self.slider.bind("<ButtonPress-1>", lambda _e: setattr(self, "_dragging", True))
        self.slider.bind("<ButtonRelease-1>", self._on_release)
        self.length_label = ctk.CTkLabel(center, text="0:00", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, width=44)
        self.length_label.grid(row=1, column=2)

        # 右：音量
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=2, padx=(8, 18))
        ctk.CTkLabel(right, text=t.Icon.VOLUME, font=t.icon_font(15), width=20).pack(side="left", padx=(0, 4))
        self.volume = ctk.CTkSlider(right, from_=0, to=100, width=100, height=14,
                                    command=self.controller.set_volume)
        self.volume.set(self.controller.library.prefs.get("volume", 80))
        self.volume.bind("<ButtonRelease-1>", lambda _e: self.controller.save_prefs())
        self.volume.pack(side="left")

        self.controller.add_listener(self.refresh)
        app.theme.on_apply(self._apply_theme)

    def _icon(self, master, icon, command, tooltip, size=30, accent=False):
        button = ctk.CTkButton(master, text=icon, font=t.icon_font(15 if size < 34 else 17), width=size, height=size,
                               corner_radius=size // 2, command=command, fg_color="transparent",
                               hover_color=t.NAV_HOVER, text_color=t.NAV_TEXT)
        if accent:
            self.app.theme.button(button)
        button.pack(side="left", padx=3)
        if tooltip:
            ToolTip(button, tooltip)
        return button

    def _apply_theme(self):
        fg, _, hover = self.app.theme.colors
        for slider in (self.slider, self.volume):
            slider.configure(progress_color=fg, button_color=fg, button_hover_color=hover)
        self.refresh()

    def _on_slide(self, value):
        _, duration = self.controller.position()
        self.time_label.configure(text=music.format_time(value * duration))

    def _on_release(self, _event):
        _, duration = self.controller.position()
        if duration:
            self.controller.seek(self.slider.get() * duration)
        self._dragging = False

    def refresh(self):
        track = self.controller.current
        on_music_page = getattr(self.app, "current_page", None) is self.app.pages.get("music")
        if not on_music_page or (track is None and not self.controller.queue.items):
            if self._shown:
                self.grid_remove()
                self._shown = False
            return
        if not self._shown:
            self.grid()
            self._shown = True
        fg, _, _ = self.app.theme.colors
        if track is not None:
            title = track.title if len(track.title) <= 24 else track.title[:23] + "…"
            self.title_label.configure(text=title)
            subtitle = " · ".join(x for x in (track.artist, self.controller.queue.source) if x)
            if self.controller.loading:
                subtitle = "正在緩衝…（第一次播放需要幾秒）"
            self.sub_label.configure(text=subtitle)
        self.play_button.configure(text=t.Icon.PAUSE if self.controller.playing else t.Icon.PLAY)
        self.shuffle_button.configure(text_color=fg if self.controller.queue.shuffle else t.NAV_TEXT)
        repeat = self.controller.queue.repeat
        self.repeat_button.configure(text=t.Icon.REPEAT_ONE if repeat == music.REPEAT_ONE else t.Icon.REPEAT_ALL,
                                     text_color=t.NAV_TEXT if repeat == music.REPEAT_OFF else fg)
        position, duration = self.controller.position()
        self.length_label.configure(text=music.format_time(duration))
        if not self._dragging:
            self.time_label.configure(text=music.format_time(position))
            self.slider.set(position / duration if duration else 0)
