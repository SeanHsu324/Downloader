'''影院（不含介面）：作品、集數、觀看進度、封面。

一部作品 = 一個資料夾，裡面（含子資料夾）的影片依檔名自然排序成集數。
資料存在安裝資料夾的 cinema.json，封面圖片存在 cinema_covers/。
'''

import os
import re
import subprocess
import time
import uuid

from . import config

try:
    from .log import logger
except ImportError:
    logger = None

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CINEMA_PATH = os.path.join(config.INSTALL_DIR, "cinema.json")
COVER_DIR = os.path.join(config.INSTALL_DIR, "cinema_covers")
VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".wmv", ".ts")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
COVER_NAMES = ("cover", "poster", "folder", "封面")
COVER_SIZE = (400, 600)          # 2:3
WATCHED_RATIO = 0.9              # 看超過 90% 算看完

SORT_UPDATED, SORT_TITLE, SORT_YEAR = "updated", "title", "year"
SORT_LABELS = {SORT_UPDATED: "依更新日", SORT_TITLE: "依名稱", SORT_YEAR: "依年份"}


def cinema_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[cinema] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def natural_key(text):
    """「第2集」排在「第10集」前面。"""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def list_episodes(folder):
    """資料夾（含子資料夾）中的影片，依相對路徑自然排序。"""
    episodes = []
    if not folder or not os.path.isdir(folder):
        return episodes
    for root, _, names in os.walk(folder):
        for name in names:
            if os.path.splitext(name)[1].lower() in VIDEO_EXTENSIONS:
                episodes.append(os.path.join(root, name))
    episodes.sort(key=lambda path: natural_key(os.path.relpath(path, folder)))
    return episodes


def episode_name(path):
    return os.path.splitext(os.path.basename(path))[0]


def video_duration(path):
    try:
        import mutagen
        info = mutagen.File(path)
        if info is not None and getattr(info.info, "length", 0):
            return float(info.info.length)
    except Exception:
        pass
    return 0.0


# ---------------------------------------------------------------------------
# 封面
# ---------------------------------------------------------------------------

def crop_cover(source, destination):
    """裁成 2:3 直式封面（置中裁切）後存成 jpg。"""
    from PIL import Image
    with Image.open(source) as image:
        image = image.convert("RGB")
        target_w, target_h = COVER_SIZE
        ratio = max(target_w / image.width, target_h / image.height)
        resized = image.resize((max(1, round(image.width * ratio)), max(1, round(image.height * ratio))),
                               Image.LANCZOS)
        left = (resized.width - target_w) // 2
        top = (resized.height - target_h) // 2
        resized.crop((left, top, left + target_w, top + target_h)).save(destination, "JPEG", quality=90)


def find_cover_image(folder):
    """資料夾中現成的封面圖：優先 cover/poster/folder 檔名，其次任一張圖片。"""
    if not folder or not os.path.isdir(folder):
        return None
    images = sorted((name for name in os.listdir(folder) if os.path.splitext(name)[1].lower() in IMAGE_EXTENSIONS),
                    key=natural_key)
    for name in images:
        if os.path.splitext(name)[0].lower() in COVER_NAMES:
            return os.path.join(folder, name)
    return os.path.join(folder, images[0]) if images else None


def grab_frame(video, destination, ffmpeg=None, at=None):
    """用 FFmpeg 擷取影片畫面（預設在 15% 的位置）；成功回傳 True。"""
    ffmpeg = ffmpeg or config.FFMPEG_PATH
    if not os.path.isfile(ffmpeg):
        return False
    if at is None:
        duration = video_duration(video)
        at = duration * 0.15 if duration else 30.0
    for seconds in (at, 1.0):
        try:
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{seconds:.2f}", "-i", video,
                            "-frames:v", "1", "-q:v", "3", destination],
                           capture_output=True, timeout=60, creationflags=_CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return False
        if os.path.isfile(destination) and os.path.getsize(destination) > 0:
            return True
    return False


# ---------------------------------------------------------------------------
# 影院
# ---------------------------------------------------------------------------

class Cinema:
    def __init__(self, path=CINEMA_PATH, cover_dir=COVER_DIR):
        self.path = path
        self.cover_dir = cover_dir
        data = config.read_json(path)
        shows = data.get("shows")
        self.shows = [s for s in shows if isinstance(s, dict) and s.get("id") and s.get("folder")] \
            if isinstance(shows, list) else []
        for show in self.shows:
            show.setdefault("progress", {})
            show.setdefault("favorite", False)
        self.sort = data.get("sort") if data.get("sort") in SORT_LABELS else SORT_UPDATED

    def save(self):
        try:
            config.write_json(self.path, {"shows": self.shows, "sort": self.sort})
        except OSError as error:
            log(f"寫入 cinema.json 失敗: {error}")

    # --- 作品 ---

    def show(self, show_id):
        return next((s for s in self.shows if s["id"] == show_id), None)

    def find_by_folder(self, folder):
        return next((s for s in self.shows if _key(s["folder"]) == _key(folder)), None)

    def add_show(self, folder, title=None):
        """新增作品（資料夾已在影院中時回傳原本的作品）。不會產生封面，介面層另外呼叫 make_cover。"""
        existing = self.find_by_folder(folder)
        if existing:
            return existing
        try:
            year = time.strftime("%Y/%m", time.localtime(os.path.getmtime(folder)))
        except OSError:
            year = time.strftime("%Y/%m")
        show = {
            "id": uuid.uuid4().hex[:12],
            "title": title or os.path.basename(os.path.normpath(folder)),
            "year": year,
            "folder": folder,
            "cover": "",
            "favorite": False,
            "updated": time.time(),
            "progress": {},
            "last": "",
        }
        self.shows.append(show)
        self.save()
        return show

    def update_show(self, show, **values):
        for key in ("title", "year", "folder", "favorite"):
            if key in values:
                show[key] = values[key]
        show["updated"] = time.time()
        self.save()

    def remove_show(self, show):
        """從影院移除（不刪除影片），封面圖一併刪除。"""
        self.shows = [s for s in self.shows if s["id"] != show["id"]]
        self._delete_cover_file(show)
        self.save()

    def sorted_shows(self, sort=None):
        sort = sort or self.sort
        if sort == SORT_TITLE:
            return sorted(self.shows, key=lambda s: natural_key(s.get("title", "")))
        if sort == SORT_YEAR:
            return sorted(self.shows, key=lambda s: (s.get("year", ""), s.get("updated", 0)), reverse=True)
        return sorted(self.shows, key=lambda s: s.get("updated", 0), reverse=True)

    def toggle_favorite(self, show):
        show["favorite"] = not show.get("favorite")
        self.save()
        return show["favorite"]

    # --- 封面 ---

    def cover_path(self, show):
        path = show.get("cover")
        return path if path and os.path.isfile(path) else None

    def _new_cover_path(self, show):
        os.makedirs(self.cover_dir, exist_ok=True)
        # 每次換封面都用新檔名，介面才不會讀到快取的舊圖
        return os.path.join(self.cover_dir, f"{show['id']}_{int(time.time() * 1000)}.jpg")

    def _delete_cover_file(self, show):
        old = show.get("cover")
        if old and os.path.isfile(old) and _key(os.path.dirname(old)) == _key(self.cover_dir):
            try:
                os.remove(old)
            except OSError:
                pass

    def set_cover_from_image(self, show, image_path):
        destination = self._new_cover_path(show)
        crop_cover(image_path, destination)
        self._delete_cover_file(show)
        show["cover"] = destination
        self.save()
        return destination

    def set_cover_from_video(self, show, video, at=None, ffmpeg=None):
        frame = self._new_cover_path(show) + ".frame.jpg"
        try:
            if not grab_frame(video, frame, ffmpeg, at):
                return None
            return self.set_cover_from_image(show, frame)
        finally:
            if os.path.exists(frame):
                os.remove(frame)

    def make_cover(self, show, ffmpeg=None):
        """自動封面：資料夾中的圖片 → 第一集的畫面。可在背景執行緒呼叫。"""
        image = find_cover_image(show["folder"])
        if image:
            try:
                return self.set_cover_from_image(show, image)
            except Exception as error:
                log(f"無法使用封面圖片 {image}: {error}")
        episodes = list_episodes(show["folder"])
        if episodes:
            return self.set_cover_from_video(show, episodes[0], ffmpeg=ffmpeg)
        return None

    # --- 觀看進度 ---

    def episodes(self, show):
        return list_episodes(show["folder"])

    def progress(self, show, path):
        entry = show["progress"].get(_key(path))
        return entry if isinstance(entry, dict) else {}

    def record(self, show, path, position, duration):
        """記錄觀看位置；看超過 90% 視為看完、下次從頭播。"""
        if not path:
            return
        watched = bool(duration) and position >= duration * WATCHED_RATIO
        entry = show["progress"].setdefault(_key(path), {})
        entry.update(position=0.0 if watched else round(position, 1), duration=round(duration or 0, 1))
        if watched:
            entry["watched"] = True
        show["last"] = _key(path)
        show["updated"] = time.time()

    def mark_watched(self, show, path, watched=True):
        entry = show["progress"].setdefault(_key(path), {})
        entry["watched"] = watched
        entry["position"] = 0.0
        self.save()

    def resume_point(self, show):
        """(集數索引, 開始秒數)：上次看的那一集；那一集看完了就接下一集；最後一集也看完了就從第一集重新開始。"""
        episodes = self.episodes(show)
        if not episodes:
            return None, 0.0
        keys = [_key(p) for p in episodes]
        last = show.get("last")
        if last not in keys:
            return 0, 0.0
        index = keys.index(last)
        entry = self.progress(show, episodes[index])
        if entry.get("position"):
            return index, entry["position"]
        if entry.get("watched"):
            # 看完最後一集：從第一集重新開始（觀看紀錄保留，重看時再逐集更新）
            return (index + 1, 0.0) if index + 1 < len(episodes) else (0, 0.0)
        return index, 0.0

    def last_index(self, show, episodes=None):
        """最後看的是第幾集（從 0 開始）；沒看過回傳 None。"""
        episodes = episodes if episodes is not None else self.episodes(show)
        keys = [_key(p) for p in episodes]
        return keys.index(show["last"]) if show.get("last") in keys else None
