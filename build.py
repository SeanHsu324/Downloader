'''一鍵打包與產生發佈檔。

用法（在 venv 中）：
    python build.py v1.2.0            完整流程
    python build.py v1.2.0 --skip-pyd 不重新編譯 .pyd（只改了 ui/ 時可用）

產生 release/<版本>/：
    app.zip        Downloader.exe、base_library.zip、modules/*.pyd、圖片（每次更新都會變）
    runtime.zip    第三方函式庫（只有升級套件時才會變）
    Updater.exe    更新程式
    manifest.json  每個檔案的 SHA-256；新版 Updater 依此只下載有變動的部分、清除舊檔
    update.zip     完整安裝包（含 Updater.exe），給 DownloadSetup.exe 與舊版 Updater 使用；
                   內含的 delete.txt 讓舊版 Updater 改由新版 Updater 完成更新

把 release/<版本>/ 裡的五個檔案全部上傳到 GitHub Release 即可。
'''

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(ROOT, "dist")
WORK_DIR = os.path.join(ROOT, "build")
APP_DIR = os.path.join(DIST_DIR, "Downloader")
RELEASE_ROOT = os.path.join(ROOT, "release")
SELFTEST_PDF_TEXT = "Downloader build selftest"

# 屬於 app.zip 的檔案（其餘都屬於 runtime.zip）
APP_PREFIXES = ("Downloader.exe", "_internal/base_library.zip", "_internal/modules/", "_internal/picture/")
# --- 讓 v1.1.0 以前的 Updater.exe 也能升級 ---
# 舊版 Updater 解壓 update.zip 後，會把 delete.txt 的每一行原封不動放進批次檔：
#     del /f /q "<安裝資料夾>\<這一行>" > nul 2>&1
# 舊版批次檔複製檔案的步驟有錯（只有 Updater.exe 會被換掉），所以利用這一行
# 啟動「解壓出來的新版 Updater.exe --handoff <舊版批次檔>」，由新版完成真正的更新：
#     %~dp0 = 舊版批次檔所在的 %TEMP%\downloader_update\；%~f0 = 批次檔本身（結束時會刪除自己）
#     最後的 rem 讓這一行剩下的部分變成註解。
# 新版 Updater 與 DownloadSetup 都會忽略 delete.txt。
def legacy_handoff_line(extra_args=""):
    command = r'"%~dp0extracted\Updater.exe" --handoff "%~f0"' + (" " + extra_args if extra_args else "")
    return f'_handoff" & start "" {command} & rem "'


UPDATER_EXCLUDES = ["cryptography", "Cython", "setuptools", "numpy", "PIL", "cv2", "pymupdf", "fitz"]


def step(title):
    print(f"\n=== {title} ===", flush=True)


def run(command, **kwargs):
    print("  >", " ".join(str(c) for c in command), flush=True)
    subprocess.run(command, check=True, cwd=kwargs.pop("cwd", ROOT), **kwargs)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_files(root):
    files = []
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            files.append(os.path.relpath(path, root).replace("\\", "/"))
    return sorted(files)


def is_app_file(relpath):
    return any(relpath == p or relpath.startswith(p) for p in APP_PREFIXES)


def make_zip(zip_path, root, relpaths, extra=None):
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for relpath in relpaths:
            archive.write(os.path.join(root, relpath), relpath)
        for arcname, path in (extra or {}).items():
            archive.write(path, arcname)


def make_selftest_pdf(path):
    import fitz
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), SELFTEST_PDF_TEXT, fontsize=18)
    page.draw_rect(fitz.Rect(72, 100, 400, 220))
    document.save(path)


def selftest(exe_path):
    """在暫存資料夾執行 --selftest，避免日誌等檔案寫進打包結果。"""
    with tempfile.TemporaryDirectory(prefix="downloader_build_") as temp:
        pdf = os.path.join(temp, "selftest.pdf")
        report = os.path.join(temp, "report.json")
        make_selftest_pdf(pdf)
        subprocess.run([exe_path, "--selftest", report, pdf], cwd=temp, timeout=180)
        with open(report, encoding="utf-8") as file:
            data = json.load(file)
    for result in data["results"]:
        print(f"  {'PASS' if result['ok'] else 'FAIL'} {result['name']}: {result['detail'][:80]}")
    if not data["ok"]:
        raise SystemExit("自我檢查失敗，停止發佈。")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        raise SystemExit(__doc__)
    version = args[0]
    skip_pyd = "--skip-pyd" in sys.argv
    python = sys.executable
    started = time.time()

    if not skip_pyd:
        step("1/6 編譯 module_py → modules/*.pyd")
        run([python, "py2pyd.py", "--yes"])
        for path in os.listdir(os.path.join(ROOT, "module_py")):
            if path.endswith(".c"):
                os.remove(os.path.join(ROOT, "module_py", path))
        shutil.rmtree(os.path.join(ROOT, "build_temp"), ignore_errors=True)

    step("2/6 打包 Downloader.exe")
    run([python, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", DIST_DIR, "--workpath", WORK_DIR, "Downloader.spec"])

    step("3/6 打包 Updater.exe")
    updater_dist = os.path.join(WORK_DIR, "updater_dist")
    command = [python, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
               "--name", "Updater", "--icon", os.path.join(ROOT, "pt", "ytd.ico"),
               "--add-data", f"{os.path.join(ROOT, 'pt')};pt",
               "--distpath", updater_dist, "--workpath", os.path.join(WORK_DIR, "updater_work"),
               "--specpath", os.path.join(WORK_DIR, "updater_spec")]
    for module in UPDATER_EXCLUDES:
        command += ["--exclude-module", module]
    run(command + [os.path.join(ROOT, "Updater.py")])
    updater_exe = os.path.join(updater_dist, "Updater.exe")

    step("4/6 自我檢查")
    selftest(os.path.join(APP_DIR, "Downloader.exe"))

    step("5/6 產生發佈檔")
    release_dir = os.path.join(RELEASE_ROOT, version)
    shutil.rmtree(release_dir, ignore_errors=True)
    os.makedirs(release_dir)

    files = list_files(APP_DIR)
    app_files = [f for f in files if is_app_file(f)]
    runtime_files = [f for f in files if not is_app_file(f)]
    packages = {}
    for name, relpaths in (("app.zip", app_files), ("runtime.zip", runtime_files)):
        zip_path = os.path.join(release_dir, name)
        make_zip(zip_path, APP_DIR, relpaths)
        packages[name] = {"sha256": sha256_file(zip_path), "size": os.path.getsize(zip_path), "files": relpaths}
        print(f"  {name}: {len(relpaths)} 個檔案，{os.path.getsize(zip_path) / 1048576:.1f} MB")

    shutil.copy2(updater_exe, os.path.join(release_dir, "Updater.exe"))
    handoff_file = os.path.join(WORK_DIR, "delete.txt")
    with open(handoff_file, "w", encoding="utf-8") as file:
        file.write(legacy_handoff_line() + "\n")
    make_zip(os.path.join(release_dir, "update.zip"), APP_DIR, files,
             extra={"Updater.exe": updater_exe, "delete.txt": handoff_file})
    print(f"  update.zip（完整）: {os.path.getsize(os.path.join(release_dir, 'update.zip')) / 1048576:.1f} MB")

    manifest = {
        "format": 1,
        "version": version,
        "built": time.strftime("%Y-%m-%d %H:%M:%S"),
        "packages": packages,
        "updater": {"sha256": sha256_file(updater_exe), "size": os.path.getsize(updater_exe)},
        "files": {f: sha256_file(os.path.join(APP_DIR, f)) for f in files},
    }
    with open(os.path.join(release_dir, "manifest.json"), "w", encoding="utf-8") as file:
        json.dump(manifest, file, ensure_ascii=False, indent=1)

    step("6/6 完成")
    total = sum(os.path.getsize(os.path.join(APP_DIR, f)) for f in files)
    print(f"  安裝後大小：{total / 1048576:.0f} MB，{len(files)} 個檔案")
    print(f"  發佈檔：{release_dir}")
    print(f"  耗時 {time.time() - started:.0f} 秒")


if __name__ == "__main__":
    main()
