'''Word ⇄ PDF 轉換（不含介面）。'''

import os

try:
    from .log import logger
except ImportError:
    logger = None


def word_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[word] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


SUPPORTED_EXTENSIONS = (".pdf", ".docx")


def _output_path(in_file):
    base, ext = os.path.splitext(in_file)
    return base + ("_converted.docx" if ext.lower() == ".pdf" else "_converted.pdf")


def convert_file(in_file):
    """轉換單一檔案，回傳輸出路徑；失敗時拋出例外。"""
    out_file = _output_path(in_file)
    ext = os.path.splitext(in_file)[1].lower()
    log(f"開始轉換: {in_file}")
    if ext == ".pdf":
        from pdf2docx import Converter
        converter = Converter(in_file)
        try:
            converter.convert(out_file, start=0, end=None)  # type: ignore
        finally:
            converter.close()
    elif ext == ".docx":
        from docx2pdf import convert
        convert(in_file, out_file)
    else:
        raise ValueError(f"不支援的檔案類型：{ext}")
    log(f"轉換成功: {out_file}")
    return out_file


def find_convertible_files(folder):
    """資料夾（含子資料夾）中所有 PDF 與 Word 檔，略過先前轉換出來的檔案。"""
    files = []
    for root, _, names in os.walk(folder):
        for name in names:
            stem, ext = os.path.splitext(name)
            if ext.lower() in SUPPORTED_EXTENSIONS and not stem.endswith("_converted") \
                    and not name.startswith("~$"):
                files.append(os.path.join(root, name))
    return files


def convert_many(paths, on_item=None, should_stop=None):
    """逐一轉換，回傳 (成功清單, 失敗清單[(路徑, 錯誤)])。

    on_item(index, total, path) 在每個檔案開始前呼叫。
    """
    succeeded, failed = [], []
    for index, path in enumerate(paths, start=1):
        if should_stop and should_stop():
            break
        if on_item:
            on_item(index, len(paths), path)
        try:
            succeeded.append(convert_file(path))
        except Exception as error:
            log(f"轉換失敗 {path}: {error}")
            failed.append((path, str(error)))
    return succeeded, failed
