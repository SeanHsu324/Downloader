'''網頁原始碼掃描：yt-dlp 不認得的網站，從網頁裡找出 m3u8 / mp4 等影音網址。

找得到的是寫在原始碼裡的網址（<video>、og:video、JSON 內嵌的網址、播放器參數），以及 iframe 嵌入的播放器；
由 JavaScript 執行後才產生的網址找不到。
'''

import html
import http.cookiejar
import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urljoin, urlsplit

import requests

from . import config

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/142.0.0.0 Safari/537.36")
MAX_HTML = 3 * 1024 * 1024
MAX_CANDIDATES = 15
TIMEOUT = 15

# 越前面越可能是正片（.ts 通常只是 m3u8 的片段，不列入）
MEDIA_EXTENSIONS = ("m3u8", "mpd", "mp4", "webm", "m4v", "mov", "mkv", "flv", "mp3", "m4a", "aac", "ogg", "wav")
_ABS_MEDIA_RE = re.compile(
    r"""https?://[^\s"'<>()\\]{1,2000}?\.(?:%s)(?:\?[^\s"'<>\\]{0,4000})?(?=[\s"'<>\\)]|$)"""
    % "|".join(MEDIA_EXTENSIONS), re.I)
# 相對路徑的串流（"/hls/123/master.m3u8"）：只找串流清單，mp4 這類太容易誤認
_RELATIVE_STREAM_RE = re.compile(r"""["'](/[^\s"'<>\\]{1,1000}?\.(?:m3u8|mpd)(?:\?[^\s"'<>\\]{0,2000})?)["']""", re.I)
# 播放器網址參數裡編碼過的網址（player.html?url=https%3A%2F%2F…）
_ENCODED_MEDIA_RE = re.compile(r"https?%3A%2F%2F[\w.~%+-]{1,2000}", re.I)
_IFRAME_RE = re.compile(r"""<(?:iframe|embed)\b[^>]*?\b(?:src|data-src|data-lazy-src)\s*=\s*["']([^"']+)["']""", re.I)
# 不是播放器的 iframe：廣告、統計、驗證、留言
_IGNORED_FRAMES = ("doubleclick.net", "googlesyndication.com", "googletagmanager.com", "google.com", "recaptcha.net",
                   "hcaptcha.com", "cloudflare.com", "disqus.com", "addthis.com", "adservice.")
MAX_FRAMES = 4

_TAG_SRC_RE = re.compile(r"""<(?:video|source|audio)\b[^>]*?\b(?:src|data-src)\s*=\s*["']([^"']+)["']""", re.I)
_META_RE = re.compile(
    r"""<meta[^>]+(?:property|name)\s*=\s*["'](?:og:video(?::url|:secure_url)?|twitter:player:stream)["']"""
    r"""[^>]*content\s*=\s*["']([^"']+)["']""", re.I)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_OG_TITLE_RE = re.compile(r"""<meta[^>]+property\s*=\s*["']og:title["'][^>]*content\s*=\s*"([^"]+)""", re.I)
_OG_IMAGE_RE = re.compile(r"""<meta[^>]+property\s*=\s*["']og:image["'][^>]*content\s*=\s*["']([^"']+)""", re.I)
_CHARSET_RE = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?([\w-]+)""", re.I)


@dataclass
class PageScan:
    url: str                        # 轉址後的網頁網址（下載時當作 Referer）
    title: str = ""
    thumbnail: str = ""
    media: list = field(default_factory=list)   # 影音網址，最可能是正片的在前面
    frames: list = field(default_factory=list)  # 嵌入的播放器網頁（iframe）


def media_extension(url: str) -> str:
    """網址路徑結尾的影音副檔名；不是影音檔時回傳空字串。"""
    try:
        extension = urlsplit(url).path.lower().rpartition(".")[2]
    except ValueError:
        return ""
    return extension if extension in MEDIA_EXTENSIONS else ""


def _unescape_json(text: str) -> str:
    """JSON 裡的網址會跳脫成 https:\\/\\/…\\u0026…；先還原，網址才不會在中間被截斷。"""
    return text.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/").replace("\\u0026", "&")


def scan_frames(text: str, base_url: str) -> list:
    """網頁裡嵌入的播放器（iframe）網址。"""
    found = []
    for match in _IFRAME_RE.finditer(_unescape_json(text)):
        try:
            url = urljoin(base_url, html.unescape(match.group(1)).strip())
            host = urlsplit(url).hostname or ""
        except ValueError:
            continue
        if (url.startswith(("http://", "https://")) and url not in found and url != base_url
                and not any(ignored in host for ignored in _IGNORED_FRAMES)):
            found.append(url)
    return found[:MAX_FRAMES]


def scan_html(text: str, base_url: str) -> list:
    text = _unescape_json(text)
    found = []

    def add(raw):
        try:
            url = urljoin(base_url, html.unescape(raw).strip())
            path = urlsplit(url).path.lower()
        except ValueError:
            return
        if url.startswith(("http://", "https://")) and not path.endswith(".ts") and url not in found:
            found.append(url)

    for pattern in (_META_RE, _TAG_SRC_RE):
        for match in pattern.finditer(text):
            add(match.group(1))
    for match in _ABS_MEDIA_RE.finditer(text):
        add(match.group(0))
    for match in _RELATIVE_STREAM_RE.finditer(text):
        add(match.group(1))
    for match in _ENCODED_MEDIA_RE.finditer(text):
        url = unquote(match.group(0))
        if media_extension(url):
            add(url)

    def rank(url):
        extension = media_extension(url)
        return MEDIA_EXTENSIONS.index(extension) if extension else len(MEDIA_EXTENSIONS)
    return sorted(found, key=rank)[:MAX_CANDIDATES]     # sorted 是穩定排序：同類型維持網頁中的順序


def _cookies():
    """cookie.txt（只讀取）；requests 只會把 cookie 送給它所屬的網站。"""
    path = config.cookie_file()
    if not path:
        return None
    jar = http.cookiejar.MozillaCookieJar()
    try:
        jar.load(path, ignore_discard=True, ignore_expires=True)
    except (OSError, http.cookiejar.LoadError, UnicodeError):
        return None
    return jar


def scan_page(url: str, referer: str = "") -> PageScan:
    """下載網頁並找出裡面的影音網址（referer：嵌入這個網頁的網頁）。連線失敗時拋出 requests 的例外。"""
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,*/*", "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"}
    if referer:
        headers["Referer"] = referer
    with requests.get(url, headers=headers, cookies=_cookies(), timeout=TIMEOUT, stream=True) as response:
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if content_type and not any(kind in content_type for kind in ("text", "html", "xml", "json")):
            return PageScan(response.url)
        body = b""
        for chunk in response.iter_content(64 * 1024):
            body += chunk
            if len(body) >= MAX_HTML:
                break
        page_url = response.url
        encoding = response.encoding if "charset" in content_type else None
    if not encoding:
        match = _CHARSET_RE.search(body[:4096])
        encoding = match.group(1).decode("ascii", "ignore") if match else "utf-8"
    try:
        text = body.decode(encoding, "replace")
    except LookupError:
        text = body.decode("utf-8", "replace")

    title = _OG_TITLE_RE.search(text) or _TITLE_RE.search(text)
    image = _OG_IMAGE_RE.search(text)
    return PageScan(
        url=page_url,
        title=" ".join(html.unescape(title.group(1)).split()) if title else "",
        thumbnail=urljoin(page_url, html.unescape(image.group(1))) if image else "",
        media=scan_html(text, page_url),
        frames=scan_frames(text, page_url),
    )
