'''程式邏輯模組。

打包後（PyInstaller）只會載入此資料夾中編譯好的 .pyd。
原始碼執行時優先載入 module_py/ 的 .py，修改後不必先編譯成 .pyd 就能測試；
若要測試 .pyd，請設定環境變數 DOWNLOADER_USE_PYD=1。
'''

import os
import sys

if not getattr(sys, "frozen", False) and os.environ.get("DOWNLOADER_USE_PYD") != "1":
    _source_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "module_py")
    if os.path.isdir(_source_dir):
        __path__.insert(0, _source_dir)  # type: ignore[name-defined]
