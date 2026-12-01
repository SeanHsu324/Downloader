# Downloader

## 📌 簡介

> 下載影片工具
支援 Shorts、單一影片、播放清單、整個頻道下載
可大量下載，但短時間內下載 100 部以上影片可能會被暫時限制，通常隔天即可恢復（屬於平台行為）




---

## 📂 目錄

- [功能特色](#功能特色)

- [系統需求](#系統需求)

- [安裝方式](#%EF%B8%8F%E5%AE%89%E8%A3%9D%E6%96%B9%E5%BC%8F)

- [軟體教學和使用方法](https://seanhsu324.github.io/Downloader/#showcase)

- [程式碼分享](#程式碼分享)

- [開發與貢獻](#%E2%80%8D%E9%96%8B%E7%99%BC%E8%88%87%E8%B2%A2%E7%8D%BB)

- [授權](#授權)



---

## ✨功能特色

- 1️⃣ 免費！免費！免費！ 沒有下載次數限制
- 2️⃣ 支援下載：

 >Shorts, 
單一影片, 
播放清單, 
整個頻道
- 3️⃣ 最高 4K 畫質；設定 cookie 後也能下載年齡限制影片

- 4️⃣ 下載清單（可同時下載、暫停、繼續）、下載前預覽、下載紀錄、字幕

- 5️⃣ 音樂播放：播放下載的 MP3 / MP4，建立自己的歌單；**直接播放** YouTube 網址的聲音（不必下載，可和本機歌曲放進同一個歌單）

- 6️⃣ 影院：把下載的影片整理成作品與集數，自訂封面，記住看到哪裡

- 7️⃣ 靈動島：關閉主視窗後在螢幕邊緣顯示播放、下載進度與小工具
  > 剪貼簿紀錄、檔案架、提醒事項、專注計時、CPU / GPU / 記憶體使用量、
  > 顯示並控制 Spotify、瀏覽器等其他程式的播放、Claude Code / Codex 工作狀態；
  > 多種主題與瀏海造型，可停在任一邊或角落，所有選項都在「靈動島」頁設定

- 8️⃣ 其他工具：PDF ⇄ Word、擷取音訊、轉成 H.264 相容格式

- 9️⃣ 深色 / 淺色模式，可自由更換喜歡的顏色主題



---

## 💻系統需求

- Windows 10 以上

- Python 3.12（原始碼執行時）



---

## 🛠️安裝方式

### 🪟 Windows（推薦）

#### 🔐 安全性說明

> 本程式（.exe）在執行時，Windows 可能會顯示安全性警告。
這是正常現象，原因在於本專案尚未進行「程式碼簽章（Code Signing）」。
程式碼簽章需支付額外費用，為了能夠讓使用者免費下載與使用本工具，目前未辦理簽章，因此 Windows 可能會顯示未知來源的警告提示。
本專案為開源專案，所有程式碼皆公開於 GitHub，可自行檢視。

#### 🔒 隱私與資料安全

> 本程式不會蒐集、上傳或傳送任何使用者資料
所有下載與處理行為皆於本機端執行
cookie.txt 僅供本地使用，請勿分享給任何人
若您對安全性仍有疑慮，可自行從原始碼進行打包與執行。

#### 📄 免責聲明 (Disclaimer)
> 本專案僅供技術交流、學術研究及個人學習用途。
用途限制：請勿將本工具用於下載受版權保護、未經授權的內容，或進行任何商業用途。
服務條款：使用者在使用本工具時，應自行確保符合 YouTube 服務條款 以及所在地區的相關法律規定。
法律責任：本專案開發者對於使用者因不當使用本工具而導致的任何法律問題、帳號封禁或損失，概不承擔任何責任。

---

#### 📥 安裝步驟

1. 前往官網 https://seanhsu324.github.io/Downloader/
或 [Releases](https://github.com/SeanHsu324/Downloader/releases/latest)
下載 DownloadSetup.exe

2. 雙擊 DownloadSetup.exe，開始自動下載並安裝主程式（預設安裝到 `C:\Downloader`）

3. 之後有新版本時，程式啟動會提示更新，不需要重新安裝




---

## 🐍 Python 原始碼版本
> ⚠️ 此方式 無法自動更新，需自行手動更新 .py 檔案

安裝 Git
> https://share.google/fTlNpMDKaDorZP4lt

安裝Visual Studio
>https://visualstudio.microsoft.com/zh-hant/visual-cpp-build-tools/

勾選「使用 C++ 的桌面開發」 (Desktop development with C++)後按安裝 
完成後重開 Visual Studio code

下載node.js 放到"Downloader/nodsjs/"
> https://nodejs.org/zh-tw/download

需將nodejs.exe加入環境變數(下為教學影片)
> https://drive.google.com/file/d/1DIcaG8Bd0rJ-_edpc0w6HeFnIPU4SUjs/view?usp=drive_link

下載 FFmpeg 放到"Downloader/bin/ffmpeg/"：

> https://github.com/SeanHsu324/FFmpeg/releases/download/v1.00/ffmpeg.rar


在cmd或VScode 終端機中輸入:
```bash
git clone https://github.com/SeanHsu324/Downloader.git
cd Downloader

# 建立虛擬環境
python -m venv venv

# 允許執行虛擬環境（PowerShell）
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# 啟動虛擬環境
.\venv\Scripts\Activate

# 更新 pip 並安裝依賴
pip install --upgrade pip
pip install -r requirements.txt

#（選用）生成 pyd：原始碼執行時不需要，只有打包 exe 前才需要
python py2pyd.py
```

> 💡 原始碼執行時會直接讀取 `module_py/` 裡的 .py 檔，修改後不必重新編譯即可測試。
> 打包、發佈與上傳的步驟請見 [docs/開發筆記.md](docs/開發筆記.md)。

#### 🗂️ 專案結構

```
main.py          啟動點
build.py         一鍵打包與產生發佈檔（設定在 Downloader.spec）
Updater.py       更新程式；DownloadSetup.py 安裝程式
docs/            開發筆記
ui/              介面：app.py 主視窗、sidebar.py 側邊欄、theme.py 字型與主題色、motion.py 動畫
  pages/           download 下載、queue 下載清單、music 音樂、cinema 影院、tools 其他工具、
                   island_settings 靈動島、settings 設定
  music_player.py  音樂播放控制與底部播放列
  video.py         影院的影片播放（mpv 視窗）
  island.py        靈動島（凸片、面板、停靠位置、主題）；island_tabs.py 面板分頁
module_py/       程式邏輯（打包前編譯成 modules/*.pyd）
  config.py        路徑與 settings.json
  download.py      下載引擎（yt-dlp，可暫停 / 取消、字幕）
  download_queue.py 下載佇列（同時下載數量、排隊）
  info.py          下載前預覽（標題、縮圖、可用畫質）
  history.py       下載紀錄
  renew.py         程式與外部工具更新
  word.py          Word ⇄ PDF
  media_convert.py 擷取音訊、轉 H.264（FFmpeg）
  music.py         音樂庫、歌單、播放佇列
  player.py        播放引擎（libmpv，第一次播放時才下載到 bin/mpv）
  stream_cache.py  直接播放的聲音緩存（邊存邊播、預存下一首，關閉程式時清除）
  cinema.py        影院的作品、集數與觀看進度
  desk.py          靈動島小工具：剪貼簿、檔案架、提醒、專注計時、CPU / GPU / 記憶體
  media_sessions.py 其他程式的播放（Windows 媒體控制）
  agents.py        AI 助手狀態（只讀紀錄檔的更新時間與類型，不讀對話內容）
  oauth.py         OAuth2 下載（開發中）
  log.py           日誌
```

---

#### 🍪 cookie.txt（下載年齡限制 / 會員影片用）

cookie.txt 有內容時，程式會讓 yt-dlp 以登入狀態下載；空白檔則照一般方式下載。
程式每次都使用暫存副本，**不會修改你的 cookie.txt**。

詳細圖文教學：https://seanhsu324.github.io/Downloader/#cookies

1. 在 Chrome 線上應用程式商店安裝 [Cookie-Editor](https://chromewebstore.google.com/detail/cookie-editor/hlkenndednhfkekhgcdicdfddnkalmdm)（Edge 也能安裝）
2. 登入 youtube.com（建議使用非主要帳號），點擴充功能圖示 → Cookie-Editor，第一次使用時允許讀取「這個網站」
3. 點右下角「Export」→「Netscape」，cookie 會複製到剪貼簿
4. 程式的「設定 → 開啟安裝資料夾」，把剛才複製的文字貼進 `cookie.txt` 並存檔（第一行應為 `# Netscape HTTP Cookie File`）
5. 設定頁的 YouTube cookie 顯示「✓ 已設定」即完成

cookie 的時效很短，下載年齡限制影片失敗時請重新匯出一次；只下載一般影片時可以把 cookie.txt 清空。

> 匯出的檔案中必須包含 `SID`、`SAPISID`、`LOGIN_INFO` 等登入 cookie；只有 `__Secure-3P…` 開頭的不算登入。

#### 🍪 建立空白 cookie.txt（原始碼模式，與 main.py 放在同一資料夾）

- ⚠️ 請勿將 cookie.txt 分享給任何人
- ⚠️ 本程式不會上傳或傳送 cookie，所有行為皆於本機執行
- ⚠️ 即使為空白檔案，程式仍可正常執行

建立空白檔案：
```bash
# Linux / macOS
touch cookie.txt

# Windows CMD
type nul > cookie.txt

# Windows PowerShell
New-Item cookie.txt -ItemType File -Force
```

---

#### 📁 建立更新資料夾（原始碼模式）

在 C:\ 建立資料夾：

C:\downloadsitt

並建立 renew.json（避免錯誤，實際上不影響功能）：
```json

{
    "檔案名稱": "Downloader.exe",
    "版本": "(自行填寫版本)",
    "下載位置": "(main.py 所在資料夾路徑 如: C:\\Downloader"),
    "最後更新時間": ""
}

```
---
#### ▶️執行

執行main.py
```bush
python main.py
```

---

## 📖軟體教學和使用方法

👉 https://seanhsu324.github.io/Downloader/


---

## 💡程式碼分享

#### 🎨 HEX 顏色變暗（按鈕 hover 效果）
```python
import colorsys

def darken_color(color: str, percent: float):
    color = color.lstrip("#")
    r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)

    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    l = max(0, l - (percent / 100))

    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return f"#{int(r*255):02X}{int(g*255):02X}{int(b*255):02X}"
```
使用方式：
```python
darken_color("#80ff42", 20)

```
---

#### 🌗 判斷顏色是否為淺色（文字自動變黑 / 白）
```python
def is_light_color(hex_color):
    hex_color = hex_color.lstrip('#')
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    brightness = (r * 299 + g * 587 + b * 114) / 1000
    return brightness > 127

```
---

## 👨‍💻開發與貢獻
>
作者：[SeanHsu324](https://github.com/SeanHsu324)

歡迎 Issue / PR / Fork



---

## 📄授權

本專案採用 [MIT License](LICENSE) 授權。
你可以自由使用、修改與散布此程式碼。

© 2025 [SeanHsu324](https://github.com/SeanHsu324)
