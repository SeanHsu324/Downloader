'''Downloader 安裝 / 解除安裝程式（DownloadSetup.exe）。

安裝：從 GitHub Release 下載 update.zip（Downloader.exe + _internal），
解壓縮、寫入 c:\\downloadsitt\\renew.json、建立桌面捷徑。
ffmpeg / yt-dlp 等工具不在 zip 內，由主程式第一次啟動時自動下載。

解除安裝：只刪除本程式安裝或產生的項目（KNOWN_ITEMS + 安裝清單），
資料夾中使用者自己的檔案一律保留。
'''

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import zipfile
from tkinter import filedialog, messagebox
from tkinter.ttk import Progressbar

import requests
from PIL import Image, ImageTk


def resource_path(relative_path):
    """取得資源的正確路徑（適用於開發和打包後的環境）"""
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


picture_path = resource_path("pt\\main.png")
ico_path = resource_path("pt\\ytd.ico")

REPO_OWNER = "SeanHsu324"
REPO_NAME = "Downloader"
API_URL = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"

CONFIG_DIR = "c:\\downloadsitt"
RENEW_FILENAME = "renew.json"
DEFAULT_INSTALL_PATH = "C:\\Downloader"
APP_EXE = "Downloader.exe"
SHORTCUT_NAME = "Downloader.lnk"
MANIFEST_FILENAME = "install_manifest.json"

HTTP_HEADERS = {"User-Agent": "DownloaderSetup"}
HTTP_TIMEOUT = (15, 60)        # (連線, 每次讀取) 秒；網路中斷時不會永遠卡住
CHUNK_SIZE = 256 * 1024
PROGRESS_INTERVAL = 0.1        # 秒；進度最多每 0.1 秒更新一次畫面

# 解除安裝時會刪除的項目：安裝檔本身 + 主程式執行時產生的檔案。
# 只刪除安裝資料夾「第一層」中名稱完全相符的項目。
KNOWN_ITEMS = {
    APP_EXE, "_internal", "bin", "Updater.exe", "rerenew.exe", "delete.txt",
    "cookie.txt", "settings.json", "settings.json.tmp", "tool_versions.json",
    "download_log.txt", "download_history.json", "config", "update.zip", "update.zip.part", MANIFEST_FILENAME,
}

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class InstallCancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# 安裝 / 解除安裝邏輯（不碰介面，透過 report 回呼回報進度）
# ---------------------------------------------------------------------------

def normalize_install_path(path):
    """安裝路徑最後一層一定是 Downloader，避免直接裝進 C:\\ 或桌面等共用資料夾。"""
    path = os.path.abspath(os.path.expandvars(path.strip().strip('"')))
    if os.path.basename(path.rstrip("\\/")).lower() != "downloader":
        path = os.path.join(path, "Downloader")
    return path


def folder_has_other_files(path):
    """資料夾已存在且有 KNOWN_ITEMS 以外的內容。"""
    if not os.path.isdir(path):
        return False
    return any(name not in KNOWN_ITEMS for name in os.listdir(path))


def is_app_running():
    try:
        output = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {APP_EXE}", "/NH"],
            capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=10,
        ).stdout
        return APP_EXE.lower() in output.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.lexists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _download(url, destination, label, report, cancel):
    """下載到 .part，完成後才改名；取消或失敗時刪除 .part。"""
    temporary = destination + ".part"
    try:
        with requests.get(url, stream=True, timeout=HTTP_TIMEOUT, headers=HTTP_HEADERS) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length", 0))
            received = 0
            last_report = 0.0
            with open(temporary, "wb") as file:
                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    if cancel.is_set():
                        raise InstallCancelled()
                    file.write(chunk)
                    received += len(chunk)
                    now = time.monotonic()
                    if now - last_report >= PROGRESS_INTERVAL:
                        last_report = now
                        size = f"{received / 1048576:.1f}"
                        if total:
                            report("progress", received * 100 / total)
                            size += f" / {total / 1048576:.1f}"
                        report("status", f"正在下載 {label}… {size} MB")
        os.replace(temporary, destination)
    except BaseException:
        _remove(temporary)
        raise


def _create_shortcut(exe_path, install_path):
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    shortcut = shell.CreateShortCut(os.path.join(shell.SpecialFolders("Desktop"), SHORTCUT_NAME))
    shortcut.TargetPath = exe_path
    shortcut.WorkingDirectory = install_path
    shortcut.Description = "Downloader 應用程式"
    shortcut.save()


def _remove_shortcut(install_path):
    """只刪除指向此安裝資料夾的桌面捷徑。"""
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    shortcut_path = os.path.join(shell.SpecialFolders("Desktop"), SHORTCUT_NAME)
    if not os.path.exists(shortcut_path):
        return
    target = shell.CreateShortCut(shortcut_path).TargetPath or ""
    install_root = os.path.normcase(os.path.abspath(install_path)) + os.sep
    if os.path.normcase(os.path.abspath(target)).startswith(install_root):
        os.remove(shortcut_path)


def run_install(install_path, report, cancel, config_dir=None, create_shortcut=True):
    """背景執行緒：完整安裝流程。回傳 (版本, exe 路徑)。

    失敗或取消時，會刪除這次安裝新建立的所有檔案。
    """
    config_dir = config_dir or CONFIG_DIR
    created = []    # 這次安裝新建立的路徑，失敗時清除
    install_dir_existed = os.path.isdir(install_path)
    try:
        os.makedirs(install_path, exist_ok=True)

        report("status", "正在取得最新版本資訊…")
        response = requests.get(API_URL, timeout=HTTP_TIMEOUT, headers=HTTP_HEADERS)
        response.raise_for_status()
        data = response.json()
        latest_version = data["tag_name"]
        assets = data["assets"]

        zip_asset = next((a for a in assets if a["name"] == "update.zip"), None)
        exe_asset = next((a for a in assets if a["name"] == APP_EXE), None)
        updater_asset = next((a for a in assets if a["name"] in ("Updater.exe", "rerenew.exe")), None)
        # 新版 update.zip 已包含 Updater.exe，不必再另外下載
        targets = [zip_asset] if zip_asset else [a for a in (exe_asset, updater_asset) if a]
        if not (zip_asset or exe_asset):
            raise RuntimeError("GitHub Release 中找不到安裝檔案（update.zip）")

        installed_items = set()
        for asset in targets:
            destination = os.path.join(install_path, asset["name"])
            if not os.path.exists(destination):
                created.append(destination)
            report("progress", 0)
            _download(asset["browser_download_url"], destination, asset["name"], report, cancel)
            if asset is not zip_asset:
                installed_items.add(asset["name"])

        if zip_asset:
            zip_file = os.path.join(install_path, "update.zip")
            report("status", "正在解壓縮檔案…")
            report("progress", 0)
            with zipfile.ZipFile(zip_file) as archive:
                members = archive.infolist()
                for index, member in enumerate(members, start=1):
                    if cancel.is_set():
                        raise InstallCancelled()
                    top_level = member.filename.replace("\\", "/").split("/", 1)[0]
                    if not top_level or top_level in ("..", "."):
                        continue
                    if top_level == "delete.txt":   # 只給舊版 Updater 使用（見 build.py），不需安裝
                        continue
                    target_top = os.path.join(install_path, top_level)
                    if top_level not in installed_items and not os.path.exists(target_top):
                        created.append(target_top)
                    installed_items.add(top_level)
                    archive.extract(member, install_path)
                    if index % 50 == 0:
                        report("progress", index * 100 / len(members))
            _remove(zip_file)

        cookie_file = os.path.join(install_path, "cookie.txt")
        if not os.path.exists(cookie_file):
            open(cookie_file, "w", encoding="utf-8").close()
            created.append(cookie_file)
        installed_items.add("cookie.txt")

        # 安裝清單：解除安裝時依此刪除（未來 zip 新增的項目也能正確移除）
        manifest_path = os.path.join(install_path, MANIFEST_FILENAME)
        with open(manifest_path, "w", encoding="utf-8") as file:
            json.dump({"version": latest_version, "items": sorted(installed_items)}, file,
                      ensure_ascii=False, indent=4)
        created.append(manifest_path)

        if cancel.is_set():
            raise InstallCancelled()

        os.makedirs(config_dir, exist_ok=True)
        with open(os.path.join(config_dir, RENEW_FILENAME), "w", encoding="utf-8") as file:
            json.dump({
                "檔案名稱": APP_EXE,
                "版本": latest_version,
                "下載位置": install_path,
                "最後更新時間": "",
            }, file, indent=4, ensure_ascii=False)

        exe_path = os.path.join(install_path, APP_EXE)
        if create_shortcut and os.path.exists(exe_path):
            report("status", "正在建立捷徑…")
            try:
                _create_shortcut(exe_path, install_path)
            except Exception as error:   # 捷徑失敗不影響安裝結果
                print(f"建立捷徑失敗: {error}")

        report("progress", 100)
        return latest_version, exe_path

    except BaseException:
        for path in reversed(created):
            _remove(path)
        if not install_dir_existed:
            try:
                os.rmdir(install_path)   # 只有空資料夾才會成功
            except OSError:
                pass
        raise


def run_uninstall(renew_path, remove_shortcut=True):
    """刪除已安裝的項目，回傳 (安裝路徑, 保留下來的項目清單)。"""
    install_path = None
    try:
        with open(renew_path, "r", encoding="utf-8") as file:
            install_path = json.load(file).get("下載位置")
    except (OSError, ValueError, AttributeError):
        pass

    leftovers = []
    if install_path and os.path.isdir(install_path):
        items = set(KNOWN_ITEMS)
        try:
            with open(os.path.join(install_path, MANIFEST_FILENAME), "r", encoding="utf-8") as file:
                items.update(json.load(file).get("items", []))
        except (OSError, ValueError, AttributeError):
            pass

        for name in items:
            # 只接受第一層的單純名稱，防止清單內容指向其他位置
            if not name or name in (".", "..") or os.path.basename(name) != name or ":" in name:
                continue
            _remove(os.path.join(install_path, name))

        leftovers = os.listdir(install_path)
        if not leftovers:
            os.rmdir(install_path)

    _remove(renew_path)
    try:
        os.rmdir(os.path.dirname(renew_path))   # 只有空資料夾才會刪除
    except OSError:
        pass

    if remove_shortcut and install_path:
        try:
            _remove_shortcut(install_path)
        except Exception as error:
            print(f"刪除捷徑時發生非致命錯誤: {error}")

    return install_path, leftovers


# ---------------------------------------------------------------------------
# 介面
# ---------------------------------------------------------------------------

class InstallerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Downloader 安裝程式")
        self.root.geometry("500x420")
        self.root.resizable(False, False)
        try:
            self.root.iconbitmap(ico_path)
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.renew_path = os.path.join(CONFIG_DIR, RENEW_FILENAME)
        self.auto_open_var = tk.BooleanVar(value=True)
        self.busy = False
        self.cancel_event = threading.Event()
        self.events = queue.Queue()

        if os.path.exists(self.renew_path):
            self.create_uninstall_page()
            self.show_page("uninstall")
        else:
            self.create_disclaimer_page()
            self.create_intro_page()
            self.create_path_selection_page()
            self.create_download_page()
            self.show_page(0)

        self.root.after(50, self.process_events)

    # --- 頁面 ---

    def _side_image(self, parent):
        try:
            image = Image.open(picture_path).resize((200, 350))
            self.photo = ImageTk.PhotoImage(image)
            tk.Label(parent, image=self.photo).pack(side="left", padx=10, pady=10)
        except Exception:
            pass

    def create_intro_page(self):
        self.intro_frame = tk.Frame(self.root)
        tk.Label(self.intro_frame, text="歡迎使用 Downloader 安裝程式！\n\n本程式將引導您完成安裝流程。\n\n請點擊 '下一步' 以繼續。",
                 wraplength=220, justify="left", font=("Microsoft JhengHei", 11)).pack(side="right", padx=20, pady=20)
        self._side_image(self.intro_frame)
        btn_frame = tk.Frame(self.intro_frame)
        btn_frame.place(x=410, y=370)
        tk.Button(btn_frame, text="下一步", width=10, command=lambda: self.show_page("disclaimer")).pack(side="left", padx=5)

    def create_disclaimer_page(self):
        self.disclaimer_frame = tk.Frame(self.root)
        text_area = tk.Text(self.disclaimer_frame, wrap="word", font=("Microsoft JhengHei", 9),
                            bg="#f9f9f9", padx=10, pady=10)
        text_area.pack(expand=True, fill="both", padx=20, pady=(20, 60))
        content = (
            "🔐 安全性說明\n\n"
            "本程式（.exe）在執行時，Windows 可能會顯示安全性警告。 這是正常現象，原因在於本專案尚未進行「程式碼簽章（Code Signing）」。 "
            "程式碼簽章需支付額外費用，為了能夠讓使用者免費下載與使用本工具，目前未辦理簽章，因此 Windows 可能會顯示未知來源的警告提示。 "
            "本專案為開源專案，所有程式碼皆公開於 GitHub，可自行檢視。\n\n"
            "🔒 隱私與資料安全\n\n"
            "本程式不會蒐集、上傳或傳送任何使用者資料。所有下載與處理行為皆於本機端執行。 "
            "cookie.txt 僅供本地使用，請勿分享給任何人。若您對安全性仍有疑慮，可自行從原始碼進行打包與執行。\n\n"
            "📄 免責聲明 (Disclaimer)\n\n"
            "本專案僅供技術交流、學術研究及個人學習用途。\n"
            "● 用途限制：請勿將本工具用於下載受版權保護、未經授權的內容，或進行任何商業用途。\n"
            "● 服務條款：使用者在使用本工具時，應自行確保符合 YouTube 服務條款 以及所在地區的相關法律規定。\n"
            "● 法律責任：本專案開發者對於使用者因不當使用本工具而導致的任何法律問題、帳號封禁或損失，概不承擔任何責任。"
        )
        text_area.insert("1.0", content)
        text_area.config(state="disabled")
        btn_frame = tk.Frame(self.disclaimer_frame)
        btn_frame.place(x=320, y=370)
        tk.Button(btn_frame, text="拒絕", width=10, command=self.root.destroy).pack(side="left", padx=5)
        tk.Button(btn_frame, text="同意並繼續", width=10, command=lambda: self.show_page(1),
                  bg="#2fa572", fg="white").pack(side="left", padx=5)

    def create_path_selection_page(self):
        self.path_frame = tk.Frame(self.root)
        tk.Label(self.path_frame, text="選擇安裝路徑：", font=("Microsoft JhengHei", 10, "bold")).pack(pady=(30, 10))
        path_container = tk.Frame(self.path_frame)
        path_container.pack(pady=5, padx=20, fill="x")
        self.path_entry = tk.Entry(path_container, font=("Arial", 10))
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.path_entry.insert(0, DEFAULT_INSTALL_PATH)
        tk.Button(path_container, text="瀏覽...", command=self.browse_folder).pack(side="right")
        tk.Label(self.path_frame, text="* 安裝後將在桌面建立捷徑", fg="gray").pack(pady=5)
        tk.Checkbutton(self.path_frame, text="安裝完成後自動開啟 Downloader",
                       variable=self.auto_open_var, font=("Microsoft JhengHei", 9)).pack(pady=5)
        btn_frame = tk.Frame(self.path_frame)
        btn_frame.place(x=320, y=370)
        tk.Button(btn_frame, text="上一步", width=10, command=lambda: self.show_page("disclaimer")).pack(side="left", padx=5)
        tk.Button(btn_frame, text="安裝", width=10, command=self.start_installation,
                  bg="#2fa572", fg="white").pack(side="left", padx=5)

    def create_download_page(self):
        self.download_frame = tk.Frame(self.root)
        self.progress_label = tk.Label(self.download_frame, text="準備下載...", font=("Microsoft JhengHei", 10))
        self.progress_label.pack(pady=(120, 10))
        self.progress_bar = Progressbar(self.download_frame, length=350, mode="determinate")
        self.progress_bar.pack(pady=10)
        self.cancel_btn = tk.Button(self.download_frame, text="取消安裝", width=15, command=self.on_close)
        self.cancel_btn.pack(pady=20)
        self.finish_btn = tk.Button(self.download_frame, text="完成並關閉", width=15, command=self.root.destroy)

    def create_uninstall_page(self):
        self.uninstall_frame = tk.Frame(self.root)
        tk.Label(self.uninstall_frame, text="偵測到已安裝版本\n\n是否要解除安裝目前的 Downloader？\n\n"
                                            "（安裝資料夾中您自己的檔案不會被刪除）",
                 wraplength=220, justify="left", font=("Microsoft JhengHei", 11)).pack(side="right", padx=20, pady=20)
        self._side_image(self.uninstall_frame)
        btn_frame = tk.Frame(self.uninstall_frame)
        btn_frame.place(x=320, y=370)
        tk.Button(btn_frame, text="取消", width=10, command=self.root.destroy).pack(side="left", padx=5)
        tk.Button(btn_frame, text="解除安裝", width=10, command=self.uninstall,
                  bg="#d9534f", fg="white").pack(side="left", padx=5)

    def show_page(self, index):
        for attr in ("disclaimer_frame", "intro_frame", "path_frame", "download_frame", "uninstall_frame"):
            frame = getattr(self, attr, None)
            if frame:
                frame.pack_forget()
        frames = {0: "intro_frame", "disclaimer": "disclaimer_frame", 1: "path_frame",
                  2: "download_frame", "uninstall": "uninstall_frame"}
        getattr(self, frames[index]).pack(fill="both", expand=True)

    def browse_folder(self):
        folder = filedialog.askdirectory()
        if folder:
            self.path_entry.delete(0, tk.END)
            self.path_entry.insert(0, normalize_install_path(folder))

    # --- 安裝 ---

    def start_installation(self):
        if self.busy:
            return
        raw_path = self.path_entry.get()
        if not raw_path.strip():
            messagebox.showwarning("提示", "請輸入安裝路徑")
            return
        install_path = normalize_install_path(raw_path)
        if os.path.normcase(install_path) != os.path.normcase(os.path.abspath(raw_path.strip().strip('"'))):
            self.path_entry.delete(0, tk.END)
            self.path_entry.insert(0, install_path)
        if folder_has_other_files(install_path) and not messagebox.askyesno(
            "資料夾不是空的",
            f"{install_path}\n\n這個資料夾裡已經有其他檔案。\n確定要安裝到這裡嗎？（原有檔案不會被刪除）",
        ):
            return

        self.busy = True
        self.cancel_event.clear()
        self.progress_bar["value"] = 0
        self.progress_label["text"] = "準備下載..."
        self.finish_btn.pack_forget()
        self.cancel_btn.config(state="normal", text="取消安裝")
        self.cancel_btn.pack(pady=20)
        self.show_page(2)

        def report(kind, value):
            self.events.put((kind, value))

        def worker():
            try:
                version, exe_path = run_install(install_path, report, self.cancel_event)
                report("done", exe_path)
            except InstallCancelled:
                report("cancelled", None)
            except Exception as error:
                report("failed", error)

        threading.Thread(target=worker, daemon=True).start()

    def process_events(self):
        """主執行緒：處理背景執行緒送來的進度與結果。"""
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.progress_label["text"] = value
                elif kind == "progress":
                    self.progress_bar["value"] = value
                elif kind == "done":
                    self.on_install_done(value)
                elif kind == "cancelled":
                    self.busy = False
                    messagebox.showinfo("已取消", "安裝已取消，已下載的檔案已清除。")
                    self.root.destroy()
                    return
                elif kind == "failed":
                    self.busy = False
                    messagebox.showerror("安裝失敗", f"發生錯誤：{value}\n\n已清除這次下載的檔案，請檢查網路後再試一次。")
                    self.show_page(1)
        except queue.Empty:
            pass
        self.root.after(50, self.process_events)

    def on_install_done(self, exe_path):
        self.busy = False
        self.progress_label["text"] = "安裝完成！"
        self.progress_bar["value"] = 100
        self.cancel_btn.pack_forget()
        self.finish_btn.pack(pady=20)
        if self.auto_open_var.get() and os.path.exists(exe_path):
            subprocess.Popen([exe_path], cwd=os.path.dirname(exe_path))
            self.root.destroy()
        else:
            messagebox.showinfo("完成", "Downloader 已成功安裝！")

    def on_close(self):
        if not self.busy:
            self.root.destroy()
            return
        if self.cancel_event.is_set():
            return
        if messagebox.askyesno("取消安裝", "確定要取消安裝嗎？"):
            self.cancel_event.set()
            self.cancel_btn.config(state="disabled", text="取消中…")
            self.progress_label["text"] = "正在取消並清除檔案…"

    # --- 解除安裝 ---

    def uninstall(self):
        if is_app_running():
            messagebox.showwarning("請先關閉 Downloader", "Downloader 正在執行中，請先關閉後再解除安裝。")
            return
        try:
            install_path, leftovers = run_uninstall(self.renew_path)
        except Exception as error:
            messagebox.showerror("錯誤", f"解除安裝失敗：{error}")
            return
        if leftovers:
            shown = "\n".join(f"• {name}" for name in leftovers[:8])
            more = f"\n…另外 {len(leftovers) - 8} 項" if len(leftovers) > 8 else ""
            messagebox.showinfo(
                "解除安裝",
                f"軟體已移除。\n\n以下不是本程式建立的檔案，已保留在\n{install_path}：\n\n{shown}{more}",
            )
        else:
            messagebox.showinfo("解除安裝", "軟體已成功移除。")
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = InstallerApp(root)
    root.mainloop()
