import os
import json
import requests
import customtkinter as ctk
import subprocess
import sys
import urllib.request
import shutil
import re
import threading


try:
    from .log import logger
except ImportError:
    logger = None


def renew_set_logger(log_instance):
    global logger
    logger = log_instance  

def log(message):
    message_text = f"[renew] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


# 設定 GitHub 儲存庫資訊
REPO_OWNER = "SeanHsu324"
REPO_NAME = "Downloader"
API_URL = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"

# 設定本地存放路徑
LOCAL_CONFIG_FOLDER = "c:\\downloadsitt"
JSON_PATH = os.path.join(LOCAL_CONFIG_FOLDER, "renew.json")
SPECIAL_UPDATER_VERSION = "v1.1.0-bate.3.2"


def get_app_path():
    """取得目前執行檔所在的目錄"""
    if hasattr(sys, 'frozen'):
        return os.path.dirname(sys.executable)
    return os.path.abspath(".")

def load_local_data():
    """讀取本地版本資訊"""
    if os.path.exists(JSON_PATH):
        try:
            with open(JSON_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            log(f"讀取 JSON 失敗: {e}")
    return {}

def save_local_data(local_data):
    """儲存本地版本資訊。"""
    try:
        os.makedirs(LOCAL_CONFIG_FOLDER, exist_ok=True)
        with open(JSON_PATH, "w", encoding="utf-8") as f:
            json.dump(local_data, f, ensure_ascii=False, indent=4)
        return True
    except Exception as e:
        log(f"寫入 JSON 失敗: {e}")
        return False


def download_updater_only(version_info, app_path, local_data):
    """下載 Updater.exe，但絕不執行；成功後記錄特殊版本欄位。"""
    try:
        download_url = None
        for asset in version_info["assets"]:
            if "Updater.exe" in asset["name"]:
                download_url = asset["browser_download_url"]
                break

        if not download_url:
            log("錯誤：GitHub Release 中找不到 Updater.exe")
            return False

        save_path = os.path.join(app_path, "Updater.exe")
        log(f"正在下載更新程式（只下載，不執行）: {download_url}")
        urllib.request.urlretrieve(download_url, save_path)

        local_data["Updater.exe版本"] = SPECIAL_UPDATER_VERSION
        if not save_local_data(local_data):
            return False

        log(f"Updater.exe 已下載至 {save_path}，不會執行 Updater.exe")
        return True
    except Exception as e:
        log(f"只下載 Updater.exe 失敗: {e}")
        return False


def check_remote_version():
    """從 GitHub 取得最新版本資訊"""
    try:
        response = requests.get(API_URL, timeout=5)
        if response.status_code == 200:
            data = response.json()
            return {
                "latest_version": data["tag_name"],
                "assets": data["assets"],
                "release_notes": data.get("body", "沒有提供更新內容")
            }
    except Exception as e:
        log(f"檢查更新失敗: {e}")
    return None

def download_and_run_updater(version_info, app_path):
    """從 GitHub 下載 Updater.exe 並執行"""
    try:
        download_url = None
        # 從 assets 中尋找名稱包含 'Updater.exe' 的資源
        for asset in version_info["assets"]:
            if "Updater.exe" in asset["name"]:
                download_url = asset["browser_download_url"]
                break
        
        if not download_url:
            log("錯誤：GitHub Release 中找不到 Updater.exe")
            return

        save_path = os.path.join(app_path, "Updater.exe")
        log(f"正在下載更新程式: {download_url}")
        
        # 下載檔案
        urllib.request.urlretrieve(download_url, save_path)
        
        # 下載完後啟動並關閉主程式
        subprocess.Popen([save_path], cwd=app_path)
        sys.exit(0)
    except Exception as e:
        log(f"下載或執行 Updater 失敗: {e}")

def start_updater(version_info):
    """根據版本啟動更新程式"""
    app_path = get_app_path()
    latest_version = version_info["latest_version"]
    
    # 判斷是否符合特定前綴的強制更新條件
    Forced_update = latest_version.startswith("v1.1.0-bate.3")
    updater_exe = os.path.join(app_path, "Updater.exe")

    if Forced_update:
        # 1. 符合強制更新：只要 Updater.exe 存在就強制刪除
        if os.path.exists(updater_exe):
            try:
                os.remove(updater_exe)
                log("成功刪除舊版 Updater.exe")
            except OSError as e:
                log(f"刪除舊版 Updater 失敗: {e}")
        
        # 2. 重新下載並執行新的 Updater.exe
        download_and_run_updater(version_info, app_path)
        
    else:
        # 非強制更新：若 Updater.exe 存在則直接啟動，不存在才下載
        if os.path.exists(updater_exe):
            subprocess.Popen([updater_exe], cwd=app_path)
            sys.exit(0)
        else:
            download_and_run_updater(version_info, app_path)

def show_update_dialog(root, version_info):
    """顯示更新提示視窗"""
    latest_version = version_info["latest_version"]
    release_notes = version_info["release_notes"]
    
    Forced_update = latest_version.startswith("v1.1.0-bate.3")

    dialog = ctk.CTkToplevel(root)
    dialog.geometry("450x380")
    dialog.title("發現新版本")
    dialog.attributes("-topmost", True)

    # 根據是否為強制更新修改提示文字
    if Forced_update:
        msg = f"版本 {latest_version} 為必要更新，\n請點擊「立即更新」重裝更新程式。"
        btn_text = "重新安裝並更新"
    else:
        msg = f"發現新版本: {latest_version}\n是否立即更新?"
        btn_text = "立即更新"

    text_label = ctk.CTkLabel(dialog, text=msg, font=("Arial", 16, "bold"), wraplength=400)
    text_label.pack(pady=(20, 10))

    textbox = ctk.CTkTextbox(dialog, font=("Arial", 12))
    textbox.insert("1.0", f"更新內容：\n\n{release_notes}")
    textbox.configure(state="disabled")
    textbox.pack(pady=10, padx=20, fill="both", expand=True) 

    btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
    btn_frame.pack(side="bottom", pady=(10, 20), fill="x")

    def on_update():
        dialog.destroy()
        start_updater(version_info)

    update_btn = ctk.CTkButton(
        btn_frame, 
        text=btn_text, 
        command=on_update,
        font=("Arial", 14, "bold"),
        fg_color="#2fa572",
        hover_color="#106a43"
    )
    update_btn.pack(side="right", padx=20)

    # 若非強制更新才顯示「稍後再說」
    if not Forced_update:
        close_btn = ctk.CTkButton(
            btn_frame, 
            text="稍後再說", 
            command=dialog.destroy,
            font=("Arial", 14)
        )
        close_btn.pack(side="right", padx=5)

    dialog.grab_set()


# 外部工具更新：ffmpeg、Node.js、yt-dlp

TOOLS_BIN_FOLDER = "bin"
TOOLS_STATE_FILE = "tool_versions.json"
DENO_RELATIVE_PATH = os.path.join("deno", "deno.exe")
DENO_RELEASE_API = "https://api.github.com/repos/denoland/deno/releases/latest"
TOOL_RELATIVE_PATHS = {
    "ffmpeg.exe": os.path.join("ffmpeg", "ffmpeg.exe"),
    "node.exe": os.path.join("nodejs", "node.exe"),
    "yt-dlp.exe": os.path.join("yt_dlp", "yt-dlp.exe"),
}
TOOL_RELEASE_APIS = {
    "ffmpeg.exe": "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest",
    "yt-dlp.exe": "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest",
}
NODE_INDEX_URL = "https://nodejs.org/dist/index.json"


def _http_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Downloader"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def _tool_version(exe_path, args):
    """執行工具的版本參數；找不到或版本格式異常時回傳空字串。"""
    try:
        completed = subprocess.run(
            [exe_path, *args], capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = (completed.stdout or completed.stderr).strip()
        if exe_path.lower().endswith("ffmpeg.exe"):
            match = __import__("re").search(r"ffmpeg version\s+([^\s]+)", output)
            return match.group(1) if match else output.splitlines()[0][:80]
        return output.splitlines()[0].strip() if output else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def _latest_tool_releases():
    """取得三項工具的官方最新版本與下載資訊。"""
    releases = {}
    ffmpeg_release = _http_json(TOOL_RELEASE_APIS["ffmpeg.exe"])
    ffmpeg_asset = next(
        (asset for asset in ffmpeg_release.get("assets", [])
         if asset.get("name") == "ffmpeg-master-latest-win64-gpl.zip"), None
    )
    if ffmpeg_asset:
        releases["ffmpeg.exe"] = {
            "version": ffmpeg_release.get("tag_name", "latest"),
            "url": ffmpeg_asset["browser_download_url"],
            "archive": True,
        }

    node_releases = _http_json(NODE_INDEX_URL)
    node_release = next((item for item in node_releases if item.get("lts")), None)
    if node_release:
        node_version = node_release["version"]
        releases["node.exe"] = {
            "version": node_version,
            "url": f"https://nodejs.org/dist/{node_version}/node-{node_version}-win-x64.zip",
            "archive": True,
        }

    yt_release = _http_json(TOOL_RELEASE_APIS["yt-dlp.exe"])
    yt_asset = next(
        (asset for asset in yt_release.get("assets", []) if asset.get("name") == "yt-dlp.exe"), None
    )
    if yt_asset:
        releases["yt-dlp.exe"] = {
            "version": yt_release.get("tag_name", "latest"),
            "url": yt_asset["browser_download_url"],
            "archive": False,
        }
    return releases


def _download_file(url, destination, progress_callback):
    request = urllib.request.Request(url, headers={"User-Agent": "Downloader"})
    with urllib.request.urlopen(request, timeout=30) as response, open(destination, "wb") as output:
        total = int(response.headers.get("Content-Length", 0))
        received = 0
        while True:
            chunk = response.read(1024 * 128)
            if not chunk:
                break
            output.write(chunk)
            received += len(chunk)
            progress_callback(received / total if total else 0.0)


def _extract_exe(archive_path, exe_name, destination):
    """從 zip 中只取出 exe，直接寫到 destination。

    以前是先把 zip 內的資料夾（例如 node-v26.13.1-win-x64/）解壓到工具資料夾再複製，
    解壓出來的資料夾從沒刪除，每次更新就多一份（Node.js 每份約 90MB）。
    """
    import zipfile
    with zipfile.ZipFile(archive_path) as archive:
        candidates = [name for name in archive.namelist() if name.lower().endswith("/" + exe_name.lower()) or name.lower() == exe_name.lower()]
        if not candidates:
            raise FileNotFoundError(f"壓縮檔中找不到 {exe_name}")
        with archive.open(candidates[0]) as source, open(destination, "wb") as output:
            shutil.copyfileobj(source, output, 1024 * 1024)


# 工具資料夾中「只會是舊版殘留」的項目；其他檔案一律不碰
_LEFTOVER_PATTERNS = {
    "nodejs": re.compile(r"^node-v[\d.]+-win-x64$", re.IGNORECASE),
    "ffmpeg": re.compile(r"^ffmpeg-.*-win64-.*$", re.IGNORECASE),
    "deno": re.compile(r"^deno-x86_64-pc-windows-msvc$", re.IGNORECASE),
}
_LEFTOVER_SUFFIXES = (".download", ".download.zip")


def clean_tool_leftovers(bin_path):
    """刪除舊版更新留下的解壓資料夾與下載到一半的暫存檔，回傳釋放的位元組數。"""
    freed = 0
    for folder_name in ("nodejs", "ffmpeg", "yt_dlp", "deno"):
        folder = os.path.join(bin_path, folder_name)
        if not os.path.isdir(folder):
            continue
        pattern = _LEFTOVER_PATTERNS.get(folder_name)
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            is_leftover_dir = (pattern is not None and os.path.isdir(path) and not os.path.islink(path)
                               and pattern.match(name))
            is_leftover_file = os.path.isfile(path) and name.lower().endswith(_LEFTOVER_SUFFIXES)
            if not (is_leftover_dir or is_leftover_file):
                continue
            size = _path_size(path)
            try:
                if is_leftover_dir:
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                freed += size
                log(f"已清除舊版工具殘留: {path}")
            except OSError as error:
                log(f"無法清除 {path}（可能正在使用中，下次啟動再試）: {error}")
    if freed:
        log(f"工具資料夾清理完成，釋放 {freed / 1048576:.0f} MB")
    return freed


def _path_size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for root, _, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def _download_tool(tool_name, release, destination, progress_callback):
    import shutil
    folder = os.path.dirname(destination)
    os.makedirs(folder, exist_ok=True)
    temporary = destination + ".download"
    archive_path = temporary + ".zip"
    try:
        if release["archive"]:
            _download_file(release["url"], archive_path, progress_callback)
            _extract_exe(archive_path, tool_name, temporary)
            os.replace(temporary, destination)
        else:
            _download_file(release["url"], temporary, progress_callback)
            os.replace(temporary, destination)
        return True
    finally:
        for path in (temporary, archive_path):
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass


def _ensure_deno(down_path):
    """確認 Deno 可用；系統沒有時下載官方 Windows x64 版本。"""
    system_deno = shutil.which("deno")
    if system_deno:
        log(f"使用系統 Deno: {system_deno}")
        return system_deno

    deno_path = os.path.join(down_path, TOOLS_BIN_FOLDER, DENO_RELATIVE_PATH)
    deno_folder = os.path.dirname(deno_path)
    if not os.path.isfile(deno_path):
        release = _http_json(DENO_RELEASE_API)
        asset = next(
            (item for item in release.get("assets", [])
             if item.get("name") == "deno-x86_64-pc-windows-msvc.zip"), None
        )
        if not asset:
            raise FileNotFoundError("Deno 官方 Release 找不到 Windows x64 安裝檔")
        _download_tool(
            "deno.exe",
            {"url": asset["browser_download_url"], "archive": True, "version": release.get("tag_name", "latest")},
            deno_path,
            lambda _value: None,
        )
        log(f"Deno 已安裝至 {deno_path}")
    else:
        log(f"使用內建 Deno: {deno_path}")

    os.environ["PATH"] = deno_folder + os.pathsep + os.environ.get("PATH", "")
    return deno_path


def _call_in_ui(root, func):
    """從背景執行緒把工作交回 Tk 主執行緒。"""
    if root is None:
        return
    try:
        if hasattr(root, "call_in_ui"):
            root.call_in_ui(func)
        else:
            root.after(0, func)
    except (RuntimeError, Exception):
        pass  # 主視窗已關閉


tools_ready = threading.Event()   # 工具檢查（成功或失敗）結束後設定


def _update_tools(down_path, on_status, on_progress):
    """背景執行緒：檢查並更新 ffmpeg、Node.js、yt-dlp。不碰任何介面元件。"""
    bin_path = os.path.join(down_path, TOOLS_BIN_FOLDER)
    os.makedirs(bin_path, exist_ok=True)
    try:
        clean_tool_leftovers(bin_path)
    except Exception as error:
        log(f"清理工具資料夾失敗: {error}")
    try:
        _ensure_deno(down_path)
    except Exception as error:
        log(f"Deno 檢查或安裝失敗: {error}")

    tool_names = ("ffmpeg.exe", "node.exe", "yt-dlp.exe")
    releases = _latest_tool_releases()
    state_path = os.path.join(down_path, TOOLS_STATE_FILE)
    try:
        with open(state_path, "r", encoding="utf-8") as file:
            state = json.load(file)
        if not isinstance(state, dict):
            state = {}
    except (OSError, json.JSONDecodeError):
        state = {}

    updates = []
    recorded = {}               # 更新前記錄的遠端版本（工具使用中、這次沒換成功時還原，下次啟動再更新）
    for tool_name in tool_names:
        path = os.path.join(bin_path, TOOL_RELATIVE_PATHS[tool_name])
        local_version = _tool_version(path, ["-version"] if tool_name == "ffmpeg.exe" else ["--version"])
        remote = releases.get(tool_name)
        remote_version_key = f"{tool_name}遠端版本"
        recorded_remote_version = state.get(remote_version_key)
        recorded[tool_name] = recorded_remote_version
        if not os.path.exists(path) or (
            remote and recorded_remote_version and remote["version"] != recorded_remote_version
        ):
            updates.append((tool_name, remote))
        state[tool_name] = local_version
        if remote:
            state[remote_version_key] = remote["version"]

    for index, (tool_name, release) in enumerate(updates):
        if not release:
            log(f"找不到 {tool_name} 的官方下載資訊")
            continue
        on_status(f"正在更新 {tool_name}…")
        base = index / len(updates)
        destination = os.path.join(bin_path, TOOL_RELATIVE_PATHS[tool_name])
        try:
            _download_tool(tool_name, release, destination,
                           lambda value, base=base: on_progress(base + value / len(updates)))
        except PermissionError:
            # 檔案正在使用（例如 DC 音樂機器人正在用 yt-dlp / FFmpeg 播歌）：這次先跳過，其他工具照常更新
            log(f"{tool_name} 正在使用中，下次啟動時再更新")
            if recorded.get(tool_name):
                state[f"{tool_name}遠端版本"] = recorded[tool_name]
            else:
                state.pop(f"{tool_name}遠端版本", None)
            continue
        state[tool_name] = _tool_version(destination, ["-version"] if tool_name == "ffmpeg.exe" else ["--version"])
        state[f"{tool_name}遠端版本"] = release["version"]
        log(f"{tool_name} 已更新至 {state[tool_name] or release['version']}")

    with open(state_path, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=4)
    return state, bool(updates)


def _update_dcbot_core(down_path, on_status, on_progress):
    """DC 音樂機器人擴充（discord.py 等，有安裝才檢查）：和其他工具一起在啟動時更新。失敗不影響其他工具。"""
    from . import dcbot_core
    try:
        updated, summary = dcbot_core.update(os.path.join(down_path, TOOLS_BIN_FOLDER), on_status, on_progress)
        log(f"DC 音樂機器人擴充：{summary}" if not updated else f"DC 音樂機器人擴充已更新：{summary}")
        return updated
    except Exception as error:
        log(f"DC 音樂機器人擴充更新失敗（繼續使用目前的版本）: {error}")
        return False
    finally:
        dcbot_core.ready.set()


def check_tool_updates(down_path, root=None, on_done=None, dcbot_core=False):
    """在背景檢查工具更新，不會卡住主視窗。

    只有真的需要下載時才顯示進度視窗。完成後設定 tools_ready，
    並在主執行緒呼叫 on_done(state)。
    dcbot_core=True（有安裝 DC 音樂機器人擴充）時也檢查擴充的更新；檢查完才讓機器人啟動。
    """
    tools_ready.clear()
    if dcbot_core:
        from . import dcbot_core as core
        core.ready.clear()
    window = {"win": None, "status": None, "bar": None}

    def ui(func):
        _call_in_ui(root, func)

    def ensure_window():
        if window["win"] is not None or root is None:
            return
        win = ctk.CTkToplevel(root)
        win.title("更新下載工具")
        win.geometry("360x125")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        status = ctk.CTkLabel(win, text="正在更新工具…", font=("Arial", 14))
        status.pack(pady=(18, 8))
        bar = ctk.CTkProgressBar(win, width=300, height=12)
        bar.set(0)
        bar.pack(pady=4)
        window.update(win=win, status=status, bar=bar)

    def on_status(text):
        def apply():
            ensure_window()
            if window["status"] is not None:
                window["status"].configure(text=text)
        ui(apply)

    def on_progress(value):
        ui(lambda: window["bar"].set(min(max(value, 0.0), 1.0)) if window["bar"] is not None else None)

    def finish(state):
        if window["win"] is not None:
            try:
                window["win"].destroy()
            except Exception:
                pass
        if on_done:
            on_done(state)

    def worker():
        state = {}
        try:
            try:
                state, _updated = _update_tools(down_path, on_status, on_progress)
            except Exception as error:
                log(f"工具更新失敗: {error}")
            if dcbot_core:
                ui(lambda: window["bar"].set(0) if window["bar"] is not None else None)
                _update_dcbot_core(down_path, on_status, on_progress)
        finally:
            tools_ready.set()
            if dcbot_core:
                from . import dcbot_core as core
                core.ready.set()          # 保險：不管發生什麼事，機器人都不會一直等
            ui(lambda: finish(state))

    threading.Thread(target=worker, name="ToolUpdates", daemon=True).start()


def check_for_updates_async(root, manual=False):
    """在背景檢查新版本；需要顯示對話框時交回主執行緒。"""
    def worker():
        check_for_updates(root, manual, _dialog=lambda info: _call_in_ui(root, lambda: show_update_dialog(root, info)))
    threading.Thread(target=worker, name="AppUpdateCheck", daemon=True).start()


def check_for_updates(root, manual=False, _dialog=None):
    """主進入點：檢查更新"""
    local_data = load_local_data()
    local_version = local_data.get("版本", "0.0.0")
    
    version_info = check_remote_version()
    if not version_info:
        if manual:
            log("無法連線至更新伺服器")
        return "無法連線至更新伺服器"

    # 特殊版本只在 JSON 缺少欄位時下載一次 Updater.exe，且絕不執行。
    # 欄位一旦存在，後續啟動都跳過下載，避免使用者停留在 3.2 時重複下載。
    if (
        local_version == SPECIAL_UPDATER_VERSION
        and "Updater.exe版本" not in local_data
    ):
        log(f"偵測到 {SPECIAL_UPDATER_VERSION} 且 JSON 缺少 Updater.exe版本，直接下載但不執行")
        if download_updater_only(version_info, get_app_path(), local_data):
            return "已下載 Updater.exe（未執行）"
        return "下載 Updater.exe 失敗"

    if local_version == SPECIAL_UPDATER_VERSION and "Updater.exe版本" in local_data:
        log("JSON 已有 Updater.exe版本，跳過 Updater.exe 下載與執行")

    latest_version = version_info["latest_version"]
    
    if latest_version != local_version:
        # 有新版本時彈出對話框
        (_dialog or (lambda info: show_update_dialog(root, info)))(version_info)
   