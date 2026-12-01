'''音樂庫（不含介面）：掃描歌曲、最愛、歌單、播放佇列。

資料存在安裝資料夾的 music.json：
    folders    除了下載資料夾以外，使用者加入的音樂資料夾
    favorites  最愛的歌曲路徑
    playlists  [{"name": 名稱, "items": [路徑或網址, ...]}]
    streams    「直接播放」的網址（只播聲音，播放時存到緩存，不下載到下載資料夾）
    meta       {路徑: {"mtime", "title", "artist", "duration"}}，避免每次都重新讀取標籤
    prefs      播放設定：音量、隨機、重複
'''

import os
import random
import threading
from dataclasses import dataclass

from . import config

try:
    from .log import logger
except ImportError:
    logger = None

MUSIC_PATH = os.path.join(config.INSTALL_DIR, "music.json")
AUDIO_EXTENSIONS = (".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma")
VIDEO_EXTENSIONS = (".mp4", ".m4v", ".webm", ".mkv", ".mov")
EXTENSIONS = AUDIO_EXTENSIONS + VIDEO_EXTENSIONS

REPEAT_OFF, REPEAT_ALL, REPEAT_ONE = "off", "all", "one"
REPEAT_MODES = (REPEAT_OFF, REPEAT_ALL, REPEAT_ONE)


def music_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[music] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


def is_url(path):
    return isinstance(path, str) and path.startswith(("http://", "https://"))


def _key(path):
    """Windows 路徑不分大小寫：比對用正規化後的路徑（網址不變）。"""
    if is_url(path):
        return path
    return os.path.normcase(os.path.abspath(path))


@dataclass
class Track:
    path: str
    title: str
    artist: str = ""
    duration: float = 0.0
    mtime: float = 0.0

    @property
    def ext(self):
        if is_url(self.path):
            return "網路"
        return os.path.splitext(self.path)[1].lstrip(".").upper()

    @property
    def is_video(self):
        return not is_url(self.path) and os.path.splitext(self.path)[1].lower() in VIDEO_EXTENSIONS


def read_tags(path):
    """(標題, 演出者, 長度秒數)；讀不到時標題用檔名。"""
    title = os.path.splitext(os.path.basename(path))[0]
    artist, duration = "", 0.0
    try:
        import mutagen
        info = mutagen.File(path, easy=True)
        if info is not None:
            duration = float(getattr(info.info, "length", 0.0) or 0.0)
            tags = info.tags or {}
            title = (tags.get("title") or [title])[0] or title
            artist = (tags.get("artist") or [""])[0]
    except Exception:
        pass
    return title, artist, duration


def format_time(seconds):
    seconds = int(seconds or 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


class MusicLibrary:
    def __init__(self, path=MUSIC_PATH):
        self.path = path
        data = config.read_json(path)
        self.folders = [f for f in data.get("folders", []) if isinstance(f, str)]
        self.favorites = [f for f in data.get("favorites", []) if isinstance(f, str)]
        self.playlists = [p for p in data.get("playlists", [])
                          if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("items"), list)]
        self.streams = [u for u in data.get("streams", []) if is_url(u)]
        meta = data.get("meta")
        self.meta = meta if isinstance(meta, dict) else {}
        prefs = data.get("prefs")
        self.prefs = {"volume": 80, "shuffle": False, "repeat": REPEAT_OFF, "video_volume": 100}
        if isinstance(prefs, dict):
            self.prefs.update({k: v for k, v in prefs.items() if k in self.prefs})
        self.tracks = []            # 掃描結果，新的在前
        self._by_key = {}
        self._lock = threading.Lock()

    def save(self):
        try:
            config.write_json(self.path, {
                "folders": self.folders, "favorites": self.favorites,
                "playlists": self.playlists, "streams": self.streams, "meta": self.meta, "prefs": self.prefs,
            })
        except OSError as error:
            log(f"寫入 music.json 失敗: {error}")

    # --- 掃描 ---

    def scan(self, download_folder):
        """掃描下載資料夾與加入的資料夾（可在背景執行緒呼叫）。回傳新的歌曲清單，不修改 self。"""
        with self._lock:
            meta = dict(self.meta)
        seen, tracks = set(), []
        for folder in [download_folder] + self.folders:
            if not folder or not os.path.isdir(folder):
                continue
            for root, _, names in os.walk(folder):
                for name in names:
                    if os.path.splitext(name)[1].lower() not in EXTENSIONS:
                        continue
                    path = os.path.join(root, name)
                    key = _key(path)
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        mtime = os.path.getmtime(path)
                    except OSError:
                        continue
                    cached = meta.get(key)
                    if not (isinstance(cached, dict) and cached.get("mtime") == mtime):
                        title, artist, duration = read_tags(path)
                        cached = {"mtime": mtime, "title": title, "artist": artist, "duration": duration}
                        meta[key] = cached
                    tracks.append(Track(path, cached.get("title") or name, cached.get("artist", ""),
                                        cached.get("duration", 0.0), mtime))
        tracks.sort(key=lambda track: track.mtime, reverse=True)
        # 只保留還存在的檔案或歌單用到的檔案，meta 才不會無限變大
        used = (seen | {_key(p) for p in self.favorites} | {_key(p) for pl in self.playlists for p in pl["items"]}
                | set(self.streams))
        meta = {k: v for k, v in meta.items() if k in used}
        return tracks, meta

    def apply_scan(self, tracks, meta):
        """在主執行緒套用 scan() 的結果。"""
        with self._lock:
            self.tracks = tracks
            self.meta = meta
            self._by_key = {_key(t.path): t for t in tracks}
        self.save()

    def track(self, path):
        """取得歌曲；不在掃描結果中（例如歌單裡其他資料夾的檔案）時即時建立。"""
        found = self._by_key.get(_key(path))
        if found:
            return found
        cached = self.meta.get(_key(path)) or {}
        title = cached.get("title") or ("網路音訊" if is_url(path) else os.path.splitext(os.path.basename(path))[0])
        return Track(path, title, cached.get("artist", ""), cached.get("duration", 0.0))

    def remember_duration(self, path, duration):
        """播放時才知道長度（標籤讀不到的格式）：記下來。"""
        track = self._by_key.get(_key(path))
        if track and not track.duration and duration:
            track.duration = duration
            entry = self.meta.get(_key(path))
            if isinstance(entry, dict):
                entry["duration"] = duration
        elif is_url(path) and duration:
            entry = self.meta.get(path)
            if isinstance(entry, dict) and not entry.get("duration"):
                entry["duration"] = duration

    # --- 直接播放（網址）---

    def add_streams(self, items):
        """加入「直接播放」：items 為 [{"url", "title", "artist", "duration"}]；回傳實際加入的網址。"""
        added = []
        for item in items:
            url = item["url"]
            self.meta[url] = {"title": item.get("title") or "", "artist": item.get("artist") or "",
                              "duration": item.get("duration") or 0.0}
            if url not in self.streams:
                self.streams.insert(len(added), url)
                added.append(url)
        self.save()
        return added

    def remove_streams(self, urls):
        remove = set(urls)
        self.streams = [u for u in self.streams if u not in remove]
        self.save()

    # --- 資料夾 ---

    def add_folder(self, folder):
        if folder and _key(folder) not in {_key(f) for f in self.folders}:
            self.folders.append(folder)
            self.save()

    def remove_folder(self, folder):
        self.folders = [f for f in self.folders if _key(f) != _key(folder)]
        self.save()

    # --- 最愛 ---

    def is_favorite(self, path):
        return _key(path) in {_key(p) for p in self.favorites}

    def toggle_favorite(self, path):
        if self.is_favorite(path):
            self.favorites = [p for p in self.favorites if _key(p) != _key(path)]
            result = False
        else:
            self.favorites.insert(0, path)
            result = True
        self.save()
        return result

    # --- 歌單 ---

    def playlist(self, name):
        return next((p for p in self.playlists if p["name"] == name), None)

    def unique_name(self, base="新歌單"):
        names = {p["name"] for p in self.playlists}
        if base not in names:
            return base
        index = 2
        while f"{base} {index}" in names:
            index += 1
        return f"{base} {index}"

    def create_playlist(self, name):
        name = name.strip()
        if not name or self.playlist(name):
            return None
        playlist = {"name": name, "items": []}
        self.playlists.append(playlist)
        self.save()
        return playlist

    def rename_playlist(self, old, new):
        new = new.strip()
        playlist = self.playlist(old)
        if not playlist or not new or (new != old and self.playlist(new)):
            return False
        playlist["name"] = new
        self.save()
        return True

    def delete_playlist(self, name):
        self.playlists = [p for p in self.playlists if p["name"] != name]
        self.save()

    def add_to_playlist(self, name, paths):
        """加入歌單（已經在裡面的不重複加入）；回傳實際加入的數量。"""
        playlist = self.playlist(name)
        if not playlist:
            return 0
        existing = {_key(p) for p in playlist["items"]}
        added = [p for p in paths if _key(p) not in existing]
        playlist["items"].extend(added)
        self.save()
        return len(added)

    def remove_from_playlist(self, name, paths):
        playlist = self.playlist(name)
        if playlist:
            remove = {_key(p) for p in paths}
            playlist["items"] = [p for p in playlist["items"] if _key(p) not in remove]
            self.save()

    def move_in_playlist(self, name, from_index, to_index):
        playlist = self.playlist(name)
        if not playlist or not (0 <= from_index < len(playlist["items"])):
            return
        item = playlist["items"].pop(from_index)
        playlist["items"].insert(max(0, min(to_index, len(playlist["items"]))), item)
        self.save()


class PlayQueue:
    """播放順序：目前清單、位置、隨機、重複。"""

    def __init__(self):
        self.items = []         # 原始順序的路徑
        self.order = []         # 實際播放順序（items 的索引）
        self.position = -1      # 在 order 中的位置
        self.shuffle = False
        self.repeat = REPEAT_OFF
        self.source = ""        # 清單名稱（顯示用）

    @property
    def current(self):
        if 0 <= self.position < len(self.order):
            return self.items[self.order[self.position]]
        return None

    def set(self, items, start_index=0, source=""):
        self.items = list(items)
        self.source = source
        self._build_order(start_index)

    def _build_order(self, start_index):
        indices = list(range(len(self.items)))
        if not indices:
            self.order, self.position = [], -1
            return
        start_index = max(0, min(start_index, len(indices) - 1))
        if self.shuffle:
            indices.remove(start_index)
            random.shuffle(indices)
            self.order = [start_index] + indices
            self.position = 0
        else:
            self.order = indices
            self.position = start_index

    def set_shuffle(self, value):
        """切換隨機時保留目前的歌曲。"""
        current_index = self.order[self.position] if 0 <= self.position < len(self.order) else 0
        self.shuffle = value
        self._build_order(current_index)

    def cycle_repeat(self):
        self.repeat = REPEAT_MODES[(REPEAT_MODES.index(self.repeat) + 1) % len(REPEAT_MODES)]
        return self.repeat

    def next(self, auto=False):
        """下一首的路徑；auto=True 表示播完自動換歌（會套用「單曲重複」）。沒有下一首時回傳 None。"""
        if not self.order:
            return None
        if auto and self.repeat == REPEAT_ONE:
            return self.current
        if self.position + 1 < len(self.order):
            self.position += 1
        elif self.repeat == REPEAT_ALL or not auto:
            if self.shuffle:
                current_index = self.order[self.position]
                rest = [i for i in range(len(self.items)) if i != current_index] or [current_index]
                random.shuffle(rest)
                self.order = rest
            self.position = 0
        else:
            return None
        return self.current

    def previous(self):
        if not self.order:
            return None
        self.position = (self.position - 1) % len(self.order)
        return self.current

    def peek_next(self):
        """自動換歌時的下一首（不改變目前位置）；用來預先緩存。"""
        if not self.order:
            return None
        if self.repeat == REPEAT_ONE:
            return self.current
        if self.position + 1 < len(self.order):
            return self.items[self.order[self.position + 1]]
        if self.repeat == REPEAT_ALL and not self.shuffle:
            return self.items[self.order[0]]
        return None
