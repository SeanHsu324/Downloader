'''影院的影片播放：開 mpv 視窗播放一部作品的集數，並記錄觀看進度。'''

import os

from modules import cinema as cinema_module  # type: ignore
from modules import player  # type: ignore
from modules.log import logger  # type: ignore

POLL_MS = 1000
SAVE_EVERY = 5          # 每 5 次輪詢寫一次檔


def log(message):
    logger.write_log(f"[video] {message}")


class VideoController:
    """同一時間只開一個影片視窗；換作品時關掉舊的再開新的。"""

    def __init__(self, app, cinema):
        self.app = app
        self.cinema = cinema
        self.player = None
        self.show = None
        self._stream_title = ""
        self._poll_id = None
        self._ticks = 0
        self._last = (None, 0.0, 0.0)       # 視窗關閉後就讀不到，先記住最後的狀態
        self._listeners = []

    def add_listener(self, callback):
        self._listeners.append(callback)

    def _notify(self):
        for callback in self._listeners:
            try:
                callback()
            except Exception as error:
                log(f"更新影院狀態失敗: {error}")

    @property
    def active(self):
        return self.player is not None

    def play(self, show, index=None, start=None):
        """播放作品：index/start 為 None 時從上次看到的地方繼續。"""
        episodes = self.cinema.episodes(show)
        if not episodes:
            return False
        if index is None:
            index, start = self.cinema.resume_point(show)
        index = max(0, min(index, len(episodes) - 1))
        if start is None:
            start = self.cinema.progress(show, episodes[index]).get("position", 0.0)
        self.app.music.ensure_installed(lambda: self._start(show, episodes, index, start or 0.0))
        return True

    def _start(self, show, episodes, index, start):
        self.close()
        if self.app.music.playing:
            self.app.music.toggle_pause()
        title = f"{show['title']} · ${{filename/no-ext}}"
        try:
            self.player = player.Player(
                window=True, title=title,
                on_closed=lambda: self.app.call_in_ui(self._on_closed),
            )
            self.player.volume = self.app.music.library.prefs.get("video_volume", 100)
            self.player.play_playlist(episodes, index, start)
        except Exception as error:
            log(f"無法播放影片: {error}")
            self.player = None
            from ui import dialogs
            dialogs.info(self.app, "無法播放", f"播放元件無法啟動：\n{error}")
            return
        self.show = show
        self._last = (episodes[index], start, 0.0)
        self._ticks = 0
        self.cinema.record(show, episodes[index], start, 0.0)
        self.cinema.save()
        self._poll()
        self._notify()

    def _poll(self):
        self._poll_id = None
        if self.player is None or self.player.closed:
            return
        path, position, duration = self.player.path, self.player.position, self.player.duration
        if path and self.show is not None:
            if path != self._last[0] and self._last[0]:
                # 換集：上一集最後的位置也要記下來（自動換集時通常已接近結尾）
                self.cinema.record(self.show, *self._last)
            self._last = (path, position, duration)
            self.cinema.record(self.show, path, position, duration)
            self._ticks += 1
            if self._ticks % SAVE_EVERY == 0:
                self.cinema.save()
                self._notify()
        self._poll_id = self.app.after(POLL_MS, self._poll)

    def _on_closed(self):
        if self.player is None:
            return
        path, position, duration = self._last
        if path and self.show is not None:
            self.cinema.record(self.show, path, position, duration)
            self.cinema.save()
        log(f"關閉影片：{os.path.basename(path or '')} 看到 {position:.0f}/{duration:.0f} 秒")
        self._cleanup()
        self._notify()

    def _cleanup(self):
        if self._poll_id is not None:
            self.app.after_cancel(self._poll_id)
            self._poll_id = None
        if self.player is not None:
            try:
                self.app.music.library.prefs["video_volume"] = int(self.player.volume)
            except Exception:
                pass
            self.player.close()
        self.player = None
        self.show = None

    def close(self):
        """關閉影片視窗（例如結束程式時）。"""
        if self.player is None:
            return
        path, position, duration = self._last
        if path and self.show is not None:
            self.cinema.record(self.show, path, position, duration)
            self.cinema.save()
        self._cleanup()

    def summary(self):
        """靈動島顯示用：(作品名稱, 集名)；沒有在播放時回傳 None。"""
        if self.player is None:
            return None
        if self.show is None:                      # 串流播放
            return self._stream_title or "線上影片", "串流播放"
        return self.show["title"], cinema_module.episode_name(self.player.path or "")

    def play_url(self, url, title=""):
        """不下載，直接在影片視窗串流播放網址（YouTube 等，用 yt-dlp 取得影片）。"""
        def start():
            self.close()
            if self.app.music.playing:
                self.app.music.toggle_pause()
            try:
                self.player = player.Player(window=True, title=title or "${media-title}",
                                            on_closed=lambda: self.app.call_in_ui(self._on_closed))
                self.player.volume = self.app.music.library.prefs.get("video_volume", 100)
                self.player.play(url)
            except Exception as error:
                log(f"無法串流播放: {error}")
                self.player = None
                from ui import dialogs
                dialogs.info(self.app, "無法播放", f"播放元件無法啟動：\n{error}")
                return
            self.show = None
            self._stream_title = title
            self._notify()
        self.app.music.ensure_installed(start)
