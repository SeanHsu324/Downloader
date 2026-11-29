'''把 yt-dlp 的英文錯誤轉成中文說明。'''

from modules import config  # type: ignore


def _login_hint() -> str:
    status = config.cookie_status()
    if status == "ok":
        return "cookie.txt 中的登入資訊可能已過期，或該帳號沒有觀看權限，請重新匯出 cookie。"
    if status == "invalid":
        return "cookie.txt 格式不正確，需要是 Netscape 格式（第一行為 # Netscape HTTP Cookie File）。"
    return "請將 YouTube 的 cookie 匯出到安裝資料夾的 cookie.txt 後再試（建議使用非主要帳號）。"


def explain_error(message: str) -> tuple:
    """回傳 (簡短標題, 說明)。"""
    lower = (message or "").lower()
    if "sign in to confirm your age" in lower or "login required" in lower or "age-restricted" in lower:
        return "需要登入", "此影片有年齡限制或需要登入才能觀看。\n" + _login_hint()
    if "members only" in lower or "member-only" in lower or "join this channel" in lower:
        return "會員限定", "此影片僅限頻道會員觀看。\n" + _login_hint()
    if "private video" in lower:
        return "私人影片", "此影片為私人影片，無法下載。"
    if "video unavailable" in lower or "is unavailable" in lower or "has been removed" in lower:
        return "影片無法使用", "影片已被刪除或在您的地區無法觀看。"
    if "429" in lower or "too many requests" in lower or "rate-limit" in lower or "rate limit" in lower:
        return "暫時被限制", "短時間內下載太多影片，YouTube 暫時限制了下載。通常隔天即可恢復。"
    if "is not a valid url" in lower or "unsupported url" in lower:
        return "網址錯誤", "無法辨識這個網址，請確認是否為 YouTube 影片、清單或頻道網址。"
    if "unable to download webpage" in lower or "getaddrinfo" in lower or "timed out" in lower \
            or "逾時" in lower:
        return "網路錯誤", "無法連線到 YouTube，請檢查網路連線後再試。"
    if "找不到" in lower or "尚未安裝" in lower:
        return "缺少工具", message
    return "下載失敗", message or "發生未知錯誤"
