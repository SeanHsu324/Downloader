'''Downloader 更新程式（Updater.exe）。

新版發佈檔（有 manifest.json）→ 增量更新：
    1. 下載 manifest.json，比對本機每個檔案的 SHA-256
    2. 只下載有變動的套件（通常只有 app.zip，約 10MB；runtime.zip 只有升級函式庫時才需要）
    3. 驗證套件的 SHA-256，解壓到暫存資料夾
    4. 先把要被覆蓋或刪除的舊檔移到備份區，再放入新檔；任何一步失敗都會還原
    5. 刪除 _internal/ 裡新版已不需要的舊檔（bin/、設定、cookie、紀錄都不會動）
    6. Updater.exe 本身有新版時，在結束後由批次檔替換

舊版發佈檔（只有 update.zip）→ 沿用原本的完整更新方式。

接手舊版更新（--handoff <舊版批次檔路徑>）：
    v1.1.0 以前的 Updater.exe 複製檔案的步驟有錯（xcopy 在隱藏視窗詢問而永遠卡住），只能換掉 Updater.exe。
    update.zip 內的 delete.txt 會讓舊版批次檔啟動「解壓縮出來的新版 Updater.exe」並帶上此參數，
    新版結束卡住的舊版批次檔後，從 renew.json 找到安裝資料夾，再執行一次正常的增量更新。
    詳見 build.py 的 LEGACY_HANDOFF_LINE。

測試用參數：Updater.py --app-dir <安裝資料夾> --source <放發佈檔的資料夾> --no-launch
'''

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import zipfile
from tkinter import messagebox
from tkinter.ttk import Progressbar

import requests

REPO_OWNER = "SeanHsu324"
REPO_NAME = "Downloader"
API_URL = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"
APP_EXE = "Downloader.exe"
UPDATER_EXE = "Updater.exe"
MANAGED_DIR = "_internal"            # 只在這個資料夾裡清除舊檔
LEGACY_LEFTOVERS = ("delete.txt",)   # 舊版更新留下、可以刪除的檔案
CONFIG_JSON = os.path.join("c:\\downloadsitt", "renew.json")
HTTP_HEADERS = {"User-Agent": "DownloaderUpdater"}
HTTP_TIMEOUT = (15, 60)
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def resource_path(relative_path):
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


ico_path = resource_path("pt/ytd.ico")


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_join(root, relpath):
    """把 manifest 裡的相對路徑接到 root；拒絕跳出 root 的路徑。"""
    path = os.path.normpath(os.path.join(root, relpath))
    root_norm = os.path.normpath(root)
    if os.path.commonpath([os.path.normcase(path), os.path.normcase(root_norm)]) != os.path.normcase(root_norm):
        raise UpdateError(f"不安全的路徑：{relpath}")
    return path


def terminate_downloader(timeout=10):
    subprocess.run(["taskkill", "/F", "/IM", APP_EXE], capture_output=True, creationflags=_CREATE_NO_WINDOW)
    deadline = time.time() + timeout
    while time.time() < deadline:
        output = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {APP_EXE}"], capture_output=True,
                                text=True, creationflags=_CREATE_NO_WINDOW).stdout
        if APP_EXE.lower() not in output.lower():
            return True
        time.sleep(0.5)
    return False


class Source:
    """發佈檔來源：GitHub Release，或測試用的本機資料夾。"""

    def __init__(self, local_dir=None):
        self.local_dir = local_dir
        self.version = None
        self.assets = {}

    def load(self):
        if self.local_dir:
            with open(os.path.join(self.local_dir, "manifest.json"), encoding="utf-8") as file:
                self.version = json.load(file).get("version", "local")
            self.assets = {name: os.path.join(self.local_dir, name) for name in os.listdir(self.local_dir)}
            return
        response = requests.get(API_URL, timeout=HTTP_TIMEOUT, headers=HTTP_HEADERS)
        response.raise_for_status()
        data = response.json()
        self.version = data["tag_name"]
        self.assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}

    def fetch(self, name, destination, on_progress=None, expected_sha256=None):
        """下載（或複製）到 destination；有 expected_sha256 時驗證，不符則刪除並報錯。"""
        location = self.assets.get(name)
        if not location:
            raise UpdateError(f"發佈檔中找不到 {name}")
        temporary = destination + ".part"
        try:
            if self.local_dir:
                shutil.copyfile(location, temporary)
            else:
                with requests.get(location, stream=True, timeout=HTTP_TIMEOUT, headers=HTTP_HEADERS) as response:
                    response.raise_for_status()
                    total = int(response.headers.get("content-length", 0))
                    received = 0
                    with open(temporary, "wb") as file:
                        for chunk in response.iter_content(chunk_size=256 * 1024):
                            file.write(chunk)
                            received += len(chunk)
                            if on_progress and total:
                                on_progress(received, total)
            if expected_sha256 and sha256_file(temporary) != expected_sha256:
                raise UpdateError(f"{name} 檔案驗證失敗（內容不完整或遭竄改），已停止更新")
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)


# ---------------------------------------------------------------------------
# 增量更新
# ---------------------------------------------------------------------------

def installed_app_dir():
    """renew.json 記錄的安裝資料夾；不存在或不像安裝資料夾時回傳 None。"""
    try:
        with open(CONFIG_JSON, encoding="utf-8") as file:
            folder = json.load(file).get("下載位置")
    except (OSError, ValueError, AttributeError):
        return None
    if isinstance(folder, str) and os.path.isfile(os.path.join(folder, APP_EXE)):
        return folder
    return None


def _list_processes(image_name):
    """回傳 [{ProcessId, ParentProcessId, CommandLine}]；查詢失敗時回傳空清單。"""
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              f"Get-CimInstance Win32_Process -Filter \"Name='{image_name}'\" | "
              "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress")
    try:
        output = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=60, creationflags=_CREATE_NO_WINDOW).stdout.strip()
        processes = json.loads(output) if output else []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    return [processes] if isinstance(processes, dict) else processes


def stop_legacy_batch(batch_path):
    """結束舊版 Updater 留下的批次檔。

    舊版批次檔接下來的 xcopy 會在隱藏視窗中詢問「檔案或目錄」而永遠卡住，
    不會自己結束（以前每次更新都會留下這個背景程序）。
    """
    marker = os.path.normcase(os.path.join(os.path.basename(os.path.dirname(batch_path)),
                                           os.path.basename(batch_path)))

    def kill(pid):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=_CREATE_NO_WINDOW)

    # 先結束批次檔（之後就不會再啟動新的 xcopy），再結束它已經啟動的 xcopy。
    # 不能用 taskkill /T：這個 Updater 也是由該批次檔啟動的子程序，/T 會連自己一起結束。
    batches = {p["ProcessId"] for p in _list_processes("cmd.exe")
               if marker in os.path.normcase(p.get("CommandLine") or "")}
    for pid in batches:
        kill(pid)
    if batches:
        for process in _list_processes("xcopy.exe"):
            if process.get("ParentProcessId") in batches:
                kill(process["ProcessId"])
    folder = os.path.dirname(batch_path)
    for name in (os.path.basename(batch_path), "run.vbs"):
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


def plan_update(app_dir, manifest):
    """回傳 (需要下載的套件, 要刪除的舊檔)。"""
    files = manifest["files"]
    changed = set()
    for relpath, expected in files.items():
        path = _safe_join(app_dir, relpath)
        if not os.path.isfile(path) or sha256_file(path) != expected:
            changed.add(relpath)
    packages = [name for name, package in manifest["packages"].items()
                if any(f in changed for f in package["files"])]

    # Windows 路徑不分大小寫：舊版是 _internal/Pythonwin/，新版是 _internal/pythonwin/，
    # 區分大小寫比對會把同一個檔案當成舊檔刪掉（剛放進去的新檔也會跟著被刪）
    known = {f.lower() for f in files}
    stale = []
    managed_root = os.path.join(app_dir, MANAGED_DIR)
    for folder, _, names in os.walk(managed_root):
        for name in names:
            relpath = os.path.relpath(os.path.join(folder, name), app_dir).replace("\\", "/")
            if relpath.lower() not in known:
                stale.append(relpath)
    stale += [name for name in LEGACY_LEFTOVERS if os.path.isfile(os.path.join(app_dir, name))]
    return packages, sorted(stale)


def apply_update(app_dir, staging_dir, stale, log=print):
    """把 staging_dir 的檔案放進 app_dir、刪除 stale。失敗時還原全部變更。"""
    backup_dir = os.path.join(app_dir, ".update_backup")
    shutil.rmtree(backup_dir, ignore_errors=True)
    moved = []      # (原本位置, 備份位置)
    added = []      # 新增的檔案（原本不存在），還原時刪除

    def backup(relpath):
        target = _safe_join(app_dir, relpath)
        if os.path.exists(target):
            saved = _safe_join(backup_dir, relpath)
            os.makedirs(os.path.dirname(saved), exist_ok=True)
            for attempt in range(5):        # 防毒軟體可能短暫鎖住檔案
                try:
                    os.replace(target, saved)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(1)
            moved.append((target, saved))
            return True
        return False

    try:
        new_files = []
        for folder, _, names in os.walk(staging_dir):
            for name in names:
                new_files.append(os.path.relpath(os.path.join(folder, name), staging_dir).replace("\\", "/"))
        for relpath in new_files:
            existed = backup(relpath)
            target = _safe_join(app_dir, relpath)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(os.path.join(staging_dir, relpath), target)
            if not existed:
                added.append(target)
        for relpath in stale:
            backup(relpath)
        log(f"已更新 {len(new_files)} 個檔案，清除 {len(stale)} 個舊檔")
    except Exception:
        log("更新失敗，正在還原…")
        for path in added:
            try:
                os.remove(path)
            except OSError:
                pass
        for target, saved in reversed(moved):
            try:
                if os.path.exists(target):
                    os.remove(target)
                os.replace(saved, target)
            except OSError:
                pass
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise

    shutil.rmtree(backup_dir, ignore_errors=True)
    _remove_empty_dirs(os.path.join(app_dir, MANAGED_DIR))


def _remove_empty_dirs(root):
    for folder, _, _ in sorted(os.walk(root), key=lambda item: -len(item[0])):
        if folder != root:
            try:
                os.rmdir(folder)    # 只有空資料夾會成功
            except OSError:
                pass


def run_incremental(source, app_dir, work_dir, status, progress):
    """回傳新版 Updater.exe 的暫存路徑（不需要更新時為 None）。"""
    status("正在比對檔案…")
    manifest_path = os.path.join(work_dir, "manifest.json")
    source.fetch("manifest.json", manifest_path)
    with open(manifest_path, encoding="utf-8") as file:
        manifest = json.load(file)

    packages, stale = plan_update(app_dir, manifest)
    total_size = sum(manifest["packages"][name]["size"] for name in packages)
    status(f"需要下載：{', '.join(packages) or '無'}（{total_size / 1048576:.1f} MB）")

    if packages or stale:
        status("正在關閉 Downloader…")
        terminate_downloader()

    staging = os.path.join(work_dir, "staging")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    done = 0
    for name in packages:
        package = manifest["packages"][name]
        zip_path = os.path.join(work_dir, name)

        def on_progress(received, total, base=done):
            progress((base + received) * 100 / max(total_size, 1))
            status(f"下載 {name}… {(base + received) / 1048576:.1f} / {total_size / 1048576:.1f} MB")

        source.fetch(name, zip_path, on_progress, expected_sha256=package["sha256"])
        done += package["size"]
        status(f"解壓縮 {name}…")
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.infolist():
                _safe_join(staging, member.filename)   # 檢查路徑安全
            archive.extractall(staging)
        os.remove(zip_path)

    status("正在套用更新…")
    apply_update(app_dir, staging, stale, log=status)
    shutil.rmtree(staging, ignore_errors=True)

    own_exe = os.path.join(app_dir, UPDATER_EXE)
    expected = manifest.get("updater", {}).get("sha256")
    if expected and "Updater.exe" in source.assets and (
            not os.path.isfile(own_exe) or sha256_file(own_exe) != expected):
        status("下載新版更新程式…")
        new_updater = os.path.join(work_dir, "Updater.exe.new")
        source.fetch("Updater.exe", new_updater, expected_sha256=expected)
        return new_updater
    return None


# ---------------------------------------------------------------------------
# 舊版完整更新（發佈檔沒有 manifest.json 時）
# ---------------------------------------------------------------------------

def run_legacy(source, app_dir, work_dir, status, progress):
    name = "update.zip" if "update.zip" in source.assets else APP_EXE
    status("正在關閉 Downloader…")
    terminate_downloader()
    path = os.path.join(work_dir, name)
    source.fetch(name, path, lambda r, t: (progress(r * 100 / t), status(f"下載中 {r * 100 / t:.1f}%")))
    staging = os.path.join(work_dir, "staging")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    if name.endswith(".zip"):
        status("正在解壓縮…")
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                _safe_join(staging, member.filename)
            archive.extractall(staging)
    else:
        shutil.copy2(path, os.path.join(staging, APP_EXE))
    new_updater = None
    for name in LEGACY_LEFTOVERS:          # 給舊版 Updater 用的檔案，不放進安裝資料夾
        if os.path.isfile(os.path.join(staging, name)):
            os.remove(os.path.join(staging, name))
    staged_updater = os.path.join(staging, UPDATER_EXE)
    if os.path.isfile(staged_updater):
        new_updater = os.path.join(work_dir, "Updater.exe.new")
        shutil.move(staged_updater, new_updater)
    status("正在套用更新…")
    apply_update(app_dir, staging, [], log=status)
    return new_updater


# ---------------------------------------------------------------------------
# 收尾：記錄版本、替換 Updater.exe、重新啟動
# ---------------------------------------------------------------------------

def record_version(version):
    try:
        data = {}
        if os.path.exists(CONFIG_JSON):
            with open(CONFIG_JSON, encoding="utf-8") as file:
                data = json.load(file)
        data["版本"] = version
        data["最後更新時間"] = time.ctime()
        with open(CONFIG_JSON, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=4, ensure_ascii=False)
    except (OSError, ValueError):
        pass


def finish(app_dir, work_dir, new_updater, launch=True):
    downloader = os.path.join(app_dir, APP_EXE)
    if not new_updater:
        if launch:
            subprocess.Popen([downloader], cwd=app_dir)
        return
    # 執行中的 Updater.exe 無法覆蓋自己：結束後由批次檔替換再啟動 Downloader
    target = os.path.join(app_dir, UPDATER_EXE)
    batch = os.path.join(work_dir, "swap_updater.bat")
    vbs = os.path.join(work_dir, "swap_updater.vbs")
    with open(batch, "w", encoding="mbcs") as file:
        file.write("@echo off\n:wait\n")
        file.write(f'tasklist /FI "IMAGENAME eq {UPDATER_EXE}" 2>nul | find /I "{UPDATER_EXE}" >nul\n')
        file.write("if not errorlevel 1 (timeout /t 1 /nobreak >nul & goto wait)\n")
        file.write(f'move /Y "{new_updater}" "{target}" >nul\n')
        if launch:
            file.write(f'start "" /D "{app_dir}" "{downloader}"\n')
        file.write(f'del "{vbs}" & del "%~f0"\n')
    with open(vbs, "w", encoding="mbcs") as file:
        file.write(f'CreateObject("WScript.Shell").Run "cmd /c ""{batch}""", 0, False\n')
    subprocess.Popen(["wscript.exe", vbs])


# ---------------------------------------------------------------------------
# 介面
# ---------------------------------------------------------------------------

def parse_args(argv):
    options = {"app_dir": None, "source": None, "launch": True, "handoff": None}
    args = iter(argv)
    for arg in args:
        if arg == "--app-dir":
            options["app_dir"] = next(args)
        elif arg == "--source":
            options["source"] = next(args)
        elif arg == "--no-launch":
            options["launch"] = False
        elif arg == "--handoff":
            options["handoff"] = next(args)
    return options


def renew_view():
    options = parse_args(sys.argv[1:])
    handoff = options["handoff"]
    if handoff:
        # 從舊版 Updater 的暫存資料夾啟動：安裝資料夾不是自己所在的位置，要從 renew.json 取得
        app_dir = options["app_dir"] or installed_app_dir()
        if not app_dir:
            messagebox.showerror("更新失敗", "找不到 Downloader 的安裝資料夾，請用 DownloadSetup.exe 重新安裝。")
            return
        # 不能用 downloader_update：舊版批次檔與解壓出來的檔案（包含正在執行的自己）都在那裡
        work_dir = os.path.join(os.environ.get("TEMP", app_dir), "downloader_update_handoff")
    else:
        app_dir = options["app_dir"] or (
            os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else os.path.abspath("."))
        work_dir = os.path.join(os.environ.get("TEMP", app_dir), "downloader_update")
    os.makedirs(work_dir, exist_ok=True)

    root = tk.Tk()
    root.title("軟體自動更新")
    root.geometry(f"420x170+{(root.winfo_screenwidth() - 420) // 2}+{(root.winfo_screenheight() - 170) // 2}")
    root.resizable(False, False)
    try:
        root.iconbitmap(ico_path)
    except tk.TclError:
        pass
    frame = tk.Frame(root, padx=20, pady=20)
    frame.pack(expand=True, fill="both")
    label = tk.Label(frame, text="正在檢查更新…", font=("Microsoft JhengHei UI", 10), wraplength=370)
    label.pack(pady=10)
    bar = Progressbar(frame, length=360, mode="determinate")
    bar.pack(pady=10)

    def status(text):
        print(text, flush=True)
        root.after(0, lambda: label.config(text=text))

    def progress(value):
        root.after(0, lambda: bar.config(value=value))

    def worker():
        try:
            if handoff:
                status("正在完成新版升級，請稍候…")
                time.sleep(3)                   # 讓舊版批次檔先放好新的 Updater.exe
                stop_legacy_batch(handoff)
                leftover = os.path.join(app_dir, "Updater.exe.old")
                if os.path.isfile(leftover):
                    try:
                        os.remove(leftover)
                    except OSError:
                        pass
            source = Source(options["source"])
            source.load()
            if "manifest.json" in source.assets:
                new_updater = run_incremental(source, app_dir, work_dir, status, progress)
            else:
                new_updater = run_legacy(source, app_dir, work_dir, status, progress)
            if not options["source"]:
                record_version(source.version)
            progress(100)
            status(f"更新完成：{source.version}")
            finish(app_dir, work_dir, new_updater, launch=options["launch"])
            root.after(800, root.destroy)
        except Exception as error:
            message = str(error)
            status(f"更新失敗：{message}")
            root.after(0, lambda: messagebox.showerror(
                "更新失敗", f"{message}\n\n程式沒有被修改，可以繼續使用目前的版本。"))
            root.after(0, root.destroy)

    root.after(300, lambda: threading.Thread(target=worker, daemon=True).start())
    root.mainloop()


if __name__ == "__main__":
    renew_view()
