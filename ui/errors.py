'''把 yt-dlp 的英文錯誤轉成中文說明。'''

from modules import config  # type: ignore


def _login_hint() -> str:
    status = config.cookie_status()
    if status == "ok":
        return "cookie.txt 中的登入資訊可能已過期，或該帳號沒有觀看權限，請重新匯出 cookie。"
    if status == "invalid":
        return "cookie.txt 格式不正確，需要是 Netscape 格式（第一行為 # Netscape HTTP Cookie File）。"
    return "請將該網站（例如 YouTube）的 cookie 匯出到安裝資料夾的 cookie.txt 後再試（建議使用非主要帳號）。"


def explain_error(message: str) -> tuple:
    """回傳 (簡短標題, 說明)。"""
    lower = (message or "").lower()
    if "sign in to confirm your age" in lower or "login required" in lower or "age-restricted" in lower:
        return "需要登入", "此影片有年齡限制或需要登入才能觀看。\n" + _login_hint()
    if "members only" in lower or "member-only" in lower or "join this channel" in lower:
        return "會員限定", "此影片僅限頻道會員觀看。\n" + _login_hint()
    if "private video" in lower:
        return "私人影片", "此影片為私人影片，無法下載。"
    if "video unavailable" in lower or "is unavailable" in lower or "has been removed" in lower \
            or "http error 404" in lower or "geo-restricted" in lower or "geo restricted" in lower:
        return "影片無法使用", "影片已被刪除或在您的地區無法觀看。"
    if "429" in lower or "too many requests" in lower or "rate-limit" in lower or "rate limit" in lower:
        return "暫時被限制", "短時間內下載太多影片，網站暫時限制了下載。通常隔天即可恢復。"
    if "drm protect" in lower:
        return "無法下載", "這部影片有 DRM 版權保護，無法下載。"
    if "http error 403" in lower or "http error 401" in lower or "cloudflare" in lower:
        return "網站拒絕存取", "這個網站不允許直接下載，或需要登入才能觀看。\n" + _login_hint()
    if "log in" in lower or "logged-in" in lower or "logged in" in lower or "login" in lower \
            or "registered users" in lower or "use --cookies" in lower:
        return "需要登入", "這部影片需要登入才能觀看。\n" + _login_hint()
    if "is not a valid url" in lower or "unsupported url" in lower or "找不到影片" in lower:
        return "找不到影片", "這個網頁裡找不到影片。\n影片如果是播放時才載入的，可以改貼 m3u8 或 mp4 的網址。"
    if "unable to obtain file audio codec" in lower:
        return "沒有聲音", "這部影片沒有聲音，無法轉成 MP3；已保留原本的影片檔。"
    if "object is not" in lower or "object has no" in lower or "no video formats found" in lower:
        return "找不到影片", "讀不到這個網頁的影片，可能是網站改版了。\n可以改貼 m3u8 或 mp4 的網址，或等 yt-dlp 更新後再試。"
    if "unable to download webpage" in lower or "getaddrinfo" in lower or "timed out" in lower \
            or "逾時" in lower:
        return "網路錯誤", "無法連線到網站，請檢查網路連線後再試。"
    if "找不到" in lower or "尚未安裝" in lower:
        return "缺少工具", message
    return "下載失敗", message or "發生未知錯誤"
