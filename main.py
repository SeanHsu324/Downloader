'''Downloader 啟動點。

專案結構：
    main.py          啟動點（本檔）
    ui/              介面（customtkinter）：app.py 主視窗、pages/ 各頁面
    module_py/       程式邏輯原始碼；打包前用 py2pyd.py 編譯成 modules/*.pyd
        config.py        路徑與 settings.json
        download.py      下載引擎（yt-dlp）
        download_queue.py 下載佇列
        info.py          下載前預覽
        history.py       下載紀錄
        local_server.py  本機接收端（瀏覽器擴充插件傳網址、匯出 cookie）
        oauth.py         OAuth2 下載（尚未開放）
        renew.py         程式與外部工具更新
        word.py          Word ⇄ PDF
        media_convert.py 擷取音訊、轉 H.264（FFmpeg）
        log.py           日誌
'''

import sys

# 打包後的自我檢查（build.py 使用），不開啟視窗、不受「只能開一個」限制
if __name__ == "__main__" and len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
    from ui import selftest
    sys.exit(selftest.run(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None))

# 只允許開一個 Downloader。必須在匯入其他模組之前檢查：
# 匯入 modules.log 就會清空 download_log.txt，第二個實例會把正在執行的那個的日誌洗掉。
from ui import single_instance

if __name__ == "__main__" and not single_instance.acquire():
    single_instance.activate_existing_window()
    sys.exit(0)

# PyInstaller 看不到 .pyd 內的 import，這裡明確匯入讓打包時一併收進去
import requests  # noqa: F401  (renew / oauth 使用)

from modules.log import logger  # type: ignore
from modules import download, local_server, media_convert, renew, word  # type: ignore

download.download_set_logger(logger)
local_server.server_set_logger(logger)
word.word_set_logger(logger)
media_convert.media_set_logger(logger)
renew.renew_set_logger(logger)


if __name__ == "__main__":
    from ui.app import run
    run()
