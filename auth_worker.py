import os
import re
import subprocess
from pytubefix import YouTube
from pytubefix.cli import on_progress

url = "https://www.youtube.com/watch?v=ux9sP9Q-2fo"
download_dir = r"C:\Users\seanh\Desktop\youtube下載"
ffmpeg_exe = r"C:\Downloader\bin\ffmpeg\ffmpeg.exe"

print("正在解析影片資訊...")

yt = YouTube(
    url,
    client='ANDROID_VR',
    use_oauth=True,
    allow_oauth_cache=True,
    on_progress_callback=on_progress
)

print(f"\n🎬 原始標題: {yt.title}")

# 1. 清理檔名非字元並限制長度
clean_title = re.sub(r'[\\/:*?"<>|#]', '_', yt.title).strip()
if len(clean_title) > 30:
    clean_title = clean_title[:30]

video = yt.streams.filter(adaptive=True, only_video=True).order_by('resolution').desc().first()
audio = yt.streams.filter(adaptive=True, only_audio=True).order_by('abr').desc().first()

print(f"📌 解析成功！準備下載畫質：{video.resolution}")

# 2. 設定暫存檔完整路徑
v_file = os.path.join(download_dir, "temp_v.mp4")
a_file = os.path.join(download_dir, "temp_a.mp4")

print("\n⬇️ [1/2] 正在下載 4K 影片軌...")
video.download(output_path=download_dir, filename="temp_v.mp4")

print("\n⬇️ [2/2] 正在下載音訊軌...")
audio.download(output_path=download_dir, filename="temp_a.mp4")

output_file = os.path.join(download_dir, f"{clean_title}.mp4")

print(f"\n⚙️ 正在合併至：{output_file}")

# 3. 執行合併（加入 errors='ignore' 避開 Windows CP950 編碼錯誤）
cmd = [ffmpeg_exe, "-y", "-i", v_file, "-i", a_file, "-c", "copy", output_file]
result = subprocess.run(cmd, capture_output=True, text=True, errors='ignore')

if result.returncode != 0:
    print("\n❌ FFmpeg 合併失敗！完整錯誤：")
    print(result.stderr)
else:
    print(f"\n🎉 成功！4K 影片已順利下載並合併完成。")
    # 成功後刪除暫存檔
    if os.path.exists(v_file): os.remove(v_file)
    if os.path.exists(a_file): os.remove(a_file)