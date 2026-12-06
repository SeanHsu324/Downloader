'''DC 音樂機器人擴充：discord.py 與語音元件（PyNaCl、davey…），需要的人再下載。

主程式不內建這些套件（約 15 MB），在「DC 音樂機器人」頁按「下載擴充」時才從 PyPI 下載：
- 解析 discord.py[voice] 2.x 最新版需要的所有套件（版本範圍照 discord.py 自己宣告的），找這台電腦能用的 wheel，
  下載後比對 PyPI 的 sha256，解壓到 <安裝資料夾>/bin/dcbot/lib-<時間>；全部完成才切換 current.json
- 裝好之後，每次開程式和 ffmpeg、yt-dlp 一起檢查更新；有新版時沒變的套件直接從舊資料夾複製，只下載有變的
- 啟動機器人前 activate() 把擴充資料夾放到 sys.path 最前面
- 舊資料夾在之後的啟動時刪除（正在使用的 .pyd 刪不掉，下次再試）

只更新同一個大版本（2.x）：3.0 可能改掉機器人用到的寫法，要等主程式更新。
這個檔案在 module_py（打包時編成 .pyd）：PyInstaller 看不到這裡 import 的 packaging，spec 要另外列出。
'''

import hashlib
import importlib
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.request
import zipfile

CORE = "discord.py"
CORE_EXTRAS = ("voice",)            # 語音需要 PyNaCl、davey
CORE_SPEC = ">=2.7.1,<3"
FOLDER = "dcbot"                    # 在 bin/ 底下
STATE = "current.json"
PYPI = "https://pypi.org/pypi"
APPROX_MB = 10                      # 介面顯示的大概大小
# 主程式本身就有、啟動時已經載入的套件：用主程式的（擴充裡放一份新的也不會生效，兩邊版本會不一致）
APP_PROVIDED = {"idna"}
# discord.py 宣告的需求不夠嚴格、實際上已知不相容的組合：選到這個版本的 discord.py 時另外加上限制
# （2.7 寫 davey>=0.1.0，但 davey 0.2 起金鑰要另外切換，2.7 不會做，結果機器人沒聲音）
KNOWN_CONSTRAINTS = {"2.7.": ["davey<0.2"]}
# 機器人自己的主要套件（判斷「這次執行已經載入舊版、要重開程式才生效」用）
BOT_MODULES = {"discord-py": "discord", "aiohttp": "aiohttp", "pynacl": "nacl", "davey": "davey"}

ready = threading.Event()           # 啟動時的更新檢查（成功、失敗或略過）結束後設定；機器人啟動前等它
ready.set()
_lock = threading.Lock()            # 安裝、更新、移除不同時進行


class NotInstalled(Exception):
    pass


def _log(message):
    try:
        from .log import logger
        logger.write_log(f"[dcbot 擴充] {message}")
    except Exception:
        pass


def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def root_dir(bin_path):
    return os.path.join(bin_path, FOLDER)


# --- 狀態 ---

_EMPTY = {"folder": None, "packages": {}}


def load_state(bin_path):
    try:
        with open(os.path.join(root_dir(bin_path), STATE), encoding="utf-8") as file:
            state = json.load(file)
        if not state.get("folder") or not os.path.isdir(os.path.join(root_dir(bin_path), state["folder"])):
            return dict(_EMPTY)
        state.setdefault("packages", {})
        return state
    except (OSError, ValueError, AttributeError):
        return dict(_EMPTY)


def _save_state(bin_path, state):
    os.makedirs(root_dir(bin_path), exist_ok=True)
    path = os.path.join(root_dir(bin_path), STATE)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=2)
    os.replace(temporary, path)


def is_installed(bin_path):
    return canonical(CORE) in load_state(bin_path).get("packages", {})


def installed_version(bin_path):
    return load_state(bin_path).get("packages", {}).get(canonical(CORE))


def folder_size(bin_path):
    state = load_state(bin_path)
    if not state.get("folder"):
        return 0
    total = 0
    for root, _dirs, names in os.walk(os.path.join(root_dir(bin_path), state["folder"])):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def app_version(name):
    """主程式本身帶的版本（只看 APP_PROVIDED）；其他套件回傳 None＝要放進擴充。"""
    if canonical(name) not in APP_PROVIDED:
        return None
    from importlib import metadata
    try:
        return metadata.version(name)
    except Exception:
        return None


# --- PyPI ---

def _http_get(url, accept="application/json"):
    """下載文字（要求 gzip：aiohttp 的版本清單不壓縮有 9 MB）。"""
    import gzip
    request = urllib.request.Request(url, headers={"User-Agent": "Downloader", "Accept": accept,
                                                   "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return body.decode("utf-8")


def _http_json(url, accept="application/json"):
    return json.loads(_http_get(url, accept))


def _supported_tags():
    try:
        from packaging import tags
        return set(tags.sys_tags())
    except Exception:            # 取不到時用 CPython 3.x / Windows 64 位元的常見標籤
        from packaging.tags import Tag
        minor = sys.version_info[1]
        result = {Tag(f"cp3{minor}", f"cp3{minor}", "win_amd64"), Tag("py3", "none", "any"),
                  Tag("py2.py3", "none", "any"), Tag(f"cp3{minor}", "none", "win_amd64")}
        result |= {Tag(f"cp3{m}", "abi3", "win_amd64") for m in range(2, minor + 1)}
        return result


class Index:
    """PyPI 查詢（Simple API 的 JSON 版本；同一次檢查內快取）。

    相依套件讀 wheel 附帶的 METADATA（PEP 658，和安裝後的一樣準）：PyPI 網頁 API 的 requires_dist
    對舊套件常常是空的（例如 PyNaCl 1.5.0 少了 cffi）。
    """

    SIMPLE = "https://pypi.org/simple"

    def __init__(self, get=_http_get):
        self.get = get
        self._wheels = {}
        self._requires = {}
        self.tags = _supported_tags()

    def wheels(self, name):
        """{版本: wheel}：這台電腦能用的 wheel（每個版本一個）。"""
        from packaging.specifiers import InvalidSpecifier, SpecifierSet
        from packaging.utils import parse_wheel_filename
        key = canonical(name)
        if key in self._wheels:
            return self._wheels[key]
        data = json.loads(self.get(f"{self.SIMPLE}/{key}/", "application/vnd.pypi.simple.v1+json"))
        python = ".".join(map(str, sys.version_info[:3]))
        result = {}
        for item in data.get("files", []):
            filename = item.get("filename", "")
            if not filename.endswith(".whl") or item.get("yanked"):
                continue
            try:
                _name, version, _build, wheel_tags = parse_wheel_filename(filename)
            except Exception:
                continue
            if not (wheel_tags & self.tags) or str(version) in result:
                continue
            try:
                if item.get("requires-python") and python not in SpecifierSet(item["requires-python"]):
                    continue
            except InvalidSpecifier:
                pass
            sha256 = (item.get("hashes") or {}).get("sha256")
            if not sha256:
                continue
            result[str(version)] = {"url": item["url"], "filename": filename, "sha256": sha256,
                                    "size": item.get("size") or 0, "version": version,
                                    "metadata": bool(item.get("core-metadata") or item.get("data-dist-info-metadata"))}
        self._wheels[key] = result
        return result

    def best(self, name, specifier):
        """符合 specifier、有可用 wheel 的最新正式版：(版本, wheel)；找不到回傳 (None, None)。"""
        candidates = [(wheel["version"], text, wheel) for text, wheel in self.wheels(name).items()
                      if not wheel["version"].is_prerelease and not wheel["version"].is_devrelease
                      and specifier.contains(wheel["version"], prereleases=False)]
        if not candidates:
            return None, None
        _version, text, wheel = max(candidates, key=lambda item: item[0])
        return text, wheel

    def requires(self, name, version):
        key = (canonical(name), version)
        if key in self._requires:
            return self._requires[key]
        wheel = self.wheels(name).get(version)
        lines = None
        if wheel and wheel["metadata"]:
            try:
                from email.parser import HeaderParser      # METADATA 是 email 標頭格式（可能有多行的欄位）
                headers = HeaderParser().parsestr(self.get(wheel["url"] + ".metadata", "*/*"))
                lines = [" ".join(value.split()) for value in headers.get_all("Requires-Dist") or []]
            except Exception:
                lines = None
        if lines is None:                                 # 沒有 METADATA 檔：改用網頁 API
            info = json.loads(self.get(f"{PYPI}/{canonical(name)}/{version}/json")).get("info", {})
            lines = info.get("requires_dist") or []
        self._requires[key] = lines
        return lines


class NeedAppUpdate(Exception):
    """新版需要的套件不能單獨更新（例如主程式也在用的套件）：要等主程式更新。"""


def plan(index, installed=None):
    """算出擴充要裝的套件：{名稱: (版本, wheel)}。

    installed(name) → 主程式已經有的版本（預設只有 APP_PROVIDED 的套件算，其他一律放進擴充）。
    """
    from packaging.requirements import Requirement
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    installed = installed or app_version
    chosen = {}
    specs = {}
    queue = [(Requirement(f"{CORE}[{','.join(CORE_EXTRAS)}]{CORE_SPEC}"), True)]
    while queue:
        requirement, prefer_latest = queue.pop(0)
        name = canonical(requirement.name)
        specs[name] = specs.get(name, SpecifierSet()) & requirement.specifier
        spec = specs[name]
        current = chosen[name][0] if name in chosen else installed(name)
        if not prefer_latest and current and spec.contains(Version(current), prereleases=True):
            continue                                   # 內建（或已選）的版本符合
        version, wheel = index.best(name, spec)
        if version is None:
            if current and spec.contains(Version(current), prereleases=True):
                continue
            raise NeedAppUpdate(f"PyPI 找不到符合 {name}{spec} 的版本")
        if name in APP_PROVIDED:
            raise NeedAppUpdate(f"{name} 需要 {spec}，要等主程式更新")
        chosen[name] = (version, wheel)
        if name == canonical(CORE):
            for prefix, extra_requirements in KNOWN_CONSTRAINTS.items():
                if version.startswith(prefix):
                    queue.extend((Requirement(text), False) for text in extra_requirements)
        extras = set(requirement.extras)
        for text in index.requires(name, version):
            dependency = Requirement(text)
            if dependency.marker is not None:
                environments = [{"extra": extra} for extra in extras] or [{"extra": ""}]
                if not any(dependency.marker.evaluate(env) for env in environments):
                    continue
            queue.append((dependency, False))
    return chosen


# --- 下載與安裝 ---

def _download(url, destination, sha256, on_progress):
    request = urllib.request.Request(url, headers={"User-Agent": "Downloader"})
    digest = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=30) as response, open(destination, "wb") as output:
        total = int(response.headers.get("Content-Length", 0))
        received = 0
        while True:
            chunk = response.read(1024 * 128)
            if not chunk:
                break
            output.write(chunk)
            digest.update(chunk)
            received += len(chunk)
            on_progress(received / total if total else 0.0)
    if digest.hexdigest() != sha256:
        raise ValueError(f"{os.path.basename(destination)} 檢查碼不符")


def _extract_wheel(path, target):
    """wheel 就是 zip：直接解壓；*.data/purelib、platlib 裡的檔案放到最上層，其他 .data（scripts 等）略過。"""
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            name = member.filename.replace("\\", "/")
            parts = name.split("/")
            if parts[0].endswith(".data"):
                if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                    continue
                name = "/".join(parts[2:])
            if not name or name.endswith("/"):
                continue
            destination = os.path.normpath(os.path.join(target, name))
            if not destination.startswith(os.path.normpath(target) + os.sep):
                raise ValueError(f"wheel 內有不安全的路徑：{member.filename}")
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            with archive.open(member) as source, open(destination, "wb") as output:
                shutil.copyfileobj(source, output, 1024 * 1024)


def _dist_infos(folder):
    """資料夾裡每個套件的 dist-info：{名稱: (版本, dist-info 路徑)}。"""
    result = {}
    if not folder or not os.path.isdir(folder):
        return result
    for name in os.listdir(folder):
        if not name.endswith(".dist-info"):
            continue
        from email.parser import HeaderParser
        try:
            with open(os.path.join(folder, name, "METADATA"), encoding="utf-8", errors="replace") as file:
                meta = HeaderParser().parse(file)
        except OSError:
            continue
        if meta.get("Name") and meta.get("Version"):
            result[canonical(meta["Name"])] = (meta["Version"].strip(), os.path.join(folder, name))
    return result


def _copy_installed(dist_info, source_folder, target):
    """把舊資料夾裡已裝好的套件（照 RECORD 列的檔案）複製到新資料夾。"""
    with open(os.path.join(dist_info, "RECORD"), encoding="utf-8") as file:
        paths = [line.rsplit(",", 2)[0] for line in file if line.strip()]
    for relative in paths:
        relative = relative.strip().strip('"')
        if not relative or relative.startswith("..") or os.path.isabs(relative):
            continue
        source = os.path.join(source_folder, relative)
        if not os.path.isfile(source):
            raise FileNotFoundError(source)
        destination = os.path.join(target, relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copy2(source, destination)


def _install(bin_path, chosen, on_status, on_progress):
    """在新的 lib 資料夾裝好所有套件（沒變的從目前的資料夾複製），完成後才切換 current.json。"""
    root = root_dir(bin_path)
    os.makedirs(root, exist_ok=True)
    previous = load_state(bin_path)
    previous_folder = os.path.join(root, previous["folder"]) if previous.get("folder") else None
    reusable = _dist_infos(previous_folder)
    folder = "lib-" + time.strftime("%Y%m%d-%H%M%S")
    partial = os.path.join(root, folder + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    os.makedirs(partial)
    try:
        to_download = []
        for name, (version, wheel) in sorted(chosen.items()):
            old = reusable.get(name)
            if old and old[0] == version:
                try:
                    _copy_installed(old[1], previous_folder, partial)
                    continue
                except (OSError, ValueError):
                    pass                                 # 舊檔不完整：改成重新下載
            to_download.append((name, version, wheel))
        total = sum(wheel["size"] or 1 for _n, _v, wheel in to_download) or 1
        done = 0
        for index, (name, version, wheel) in enumerate(to_download, 1):
            on_status(f"正在下載 {name} {version}（{index}/{len(to_download)}）")
            size = wheel["size"] or 1
            archive = os.path.join(root, wheel["filename"] + ".download")
            try:
                _download(wheel["url"], archive, wheel["sha256"],
                          lambda value, done=done, size=size: on_progress((done + value * size) / total))
                _extract_wheel(archive, partial)
            finally:
                if os.path.exists(archive):
                    os.remove(archive)
            done += size
        os.replace(partial, os.path.join(root, folder))
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    _save_state(bin_path, {"folder": folder, "packages": {n: v for n, (v, _w) in chosen.items()},
                           "updated": time.strftime("%Y-%m-%d %H:%M:%S")})
    on_progress(1.0)
    return len(to_download)


def clean_old(bin_path):
    """刪除沒在用的 lib 資料夾與下載到一半的檔案（正在使用的刪不掉，下次再試）。"""
    root = root_dir(bin_path)
    if not os.path.isdir(root):
        return
    keep = load_state(bin_path).get("folder")
    for name in os.listdir(root):
        path = os.path.join(root, name)
        old_lib = name.startswith("lib-") and name != keep and os.path.isdir(path)
        leftover = name.endswith((".download", ".tmp"))
        if not (old_lib or leftover):
            continue
        try:
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        except OSError:
            pass


# --- 對外的動作 ---

def install(bin_path, on_status=lambda _t: None, on_progress=lambda _v: None, index=None, installed=None):
    """下載並安裝擴充（「下載擴充」按鈕）。失敗時丟出例外，原本的狀態不變。回傳安裝的 discord.py 版本。"""
    with _lock:
        on_status("正在查詢最新版本…")
        chosen = plan(index or Index(), installed)
        _install(bin_path, chosen, on_status, on_progress)
        clean_old(bin_path)
        version = chosen[canonical(CORE)][0]
        _log(f"已安裝 discord.py {version}（共 {len(chosen)} 個套件）")
        return version


def update(bin_path, on_status=lambda _t: None, on_progress=lambda _v: None, index=None, installed=None):
    """啟動時的更新檢查；沒安裝擴充就不做事。回傳 (有沒有更新, 說明)。不碰介面。"""
    with _lock:
        clean_old(bin_path)
        state = load_state(bin_path)
        if canonical(CORE) not in state.get("packages", {}):
            return False, "沒有安裝擴充"
        try:
            chosen = plan(index or Index(), installed)
        except NeedAppUpdate as error:
            _log(f"{error}；繼續使用目前的版本")
            return False, str(error)
        wanted = {name: version for name, (version, _w) in chosen.items()}
        if wanted == state["packages"]:
            return False, f"discord.py {wanted[canonical(CORE)]} 已是最新"
        on_status("正在更新 DC 音樂機器人擴充…")
        downloaded = _install(bin_path, chosen, on_status, on_progress)
        clean_old(bin_path)
        changed = sorted(f"{n} {v}" for n, v in wanted.items() if state["packages"].get(n) != v)
        summary = "、".join(changed) + f"（下載 {downloaded} 個）"
        _log(f"已更新 {summary}")
        return True, summary


def uninstall(bin_path):
    """移除擴充。回傳 True＝檔案全部刪掉；False＝有檔案正在使用（重開程式後會再刪）。"""
    with _lock:
        root = root_dir(bin_path)
        if os.path.isdir(root):
            _save_state(bin_path, dict(_EMPTY))
        clean_old(bin_path)
        leftovers = [n for n in os.listdir(root) if n.startswith("lib-")] if os.path.isdir(root) else []
        _log("已移除擴充" + ("（部分檔案使用中，下次開程式再刪）" if leftovers else ""))
        return not leftovers


def activate(bin_path):
    """機器人啟動前呼叫：把擴充資料夾放到 sys.path 最前面。沒安裝時丟出 NotInstalled。回傳 {套件: 版本}。"""
    state = load_state(bin_path)
    if canonical(CORE) not in state.get("packages", {}):
        raise NotInstalled("還沒有下載 DC 音樂機器人擴充")
    folder = os.path.join(root_dir(bin_path), state["folder"])
    if folder not in sys.path:
        sys.path.insert(0, folder)
        importlib.invalidate_caches()
    return dict(state["packages"])


def loaded_elsewhere(packages):
    """這次執行中已經載入了別的版本、要重開程式才會換成擴充裡的新版的套件。"""
    result = []
    for name, module_name in BOT_MODULES.items():
        module = sys.modules.get(module_name)
        if name in packages and module is not None:
            parts = os.path.normpath(getattr(module, "__file__", "") or "").split(os.sep)
            if FOLDER not in parts:
                result.append(name)
    return result
