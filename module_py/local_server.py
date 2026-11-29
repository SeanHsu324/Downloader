'''本機接收端：讓瀏覽器擴充插件「Downloader 擴充插件」把網址與 YouTube cookie 送進程式。

只監聽 127.0.0.1:58421，並且只接受來自瀏覽器擴充功能的請求：
    - Origin 必須是 chrome-extension:// 或 moz-extension://（一般網頁無法偽造 Origin）
    - Host 必須是 127.0.0.1 / localhost（防止 DNS rebinding）

API：
    GET  /ping                 → {"app": "Downloader", "cookie": "ok" | "empty" | "invalid"}
    GET  /send_url?url=...     → 把網址帶入下載頁
    POST /cookies  {"cookies": [chrome.cookies.Cookie, ...]}
                               → 寫入 cookie.txt（只取代 YouTube 的 cookie，其他網站的保留）
'''

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from modules import config  # type: ignore

HOST = "127.0.0.1"
PORT = 58421
MAX_BODY = 2 * 1024 * 1024
ALLOWED_ORIGIN_PREFIXES = ("chrome-extension://", "moz-extension://")
# 擴充插件只會送這些網域的 cookie；寫入時也只接受、只取代這些網域
COOKIE_DOMAINS = ("youtube.com",)

_logger = None


def server_set_logger(logger):
    global _logger
    _logger = logger


def _log(message):
    if _logger is not None:
        _logger.write_log(message)


# --- cookie.txt ---

def _domain_matches(domain: str) -> bool:
    domain = domain.lstrip(".").lower()
    return any(domain == d or domain.endswith("." + d) for d in COOKIE_DOMAINS)


def _clean(value) -> str:
    text = str(value)
    if any(c in text for c in "\t\r\n"):
        raise ValueError("cookie 含有不合法的字元")
    return text


def _cookie_line(cookie: dict) -> str:
    domain = _clean(cookie["domain"])
    host_only = bool(cookie.get("hostOnly")) or not domain.startswith(".")
    if not host_only and not domain.startswith("."):
        domain = "." + domain
    expires = cookie.get("expirationDate")
    expires = int(expires) if isinstance(expires, (int, float)) and not cookie.get("session") else 0
    prefix = "#HttpOnly_" if cookie.get("httpOnly") else ""
    return "\t".join([
        prefix + domain,
        "FALSE" if host_only else "TRUE",
        _clean(cookie.get("path") or "/"),
        "TRUE" if cookie.get("secure") else "FALSE",
        str(expires),
        _clean(cookie["name"]),
        _clean(cookie.get("value", "")),
    ])


def _existing_other_lines(path: str) -> list:
    """讀出現有 cookie.txt 中「不是 YouTube」的 cookie，保留下來。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as file:
            lines = file.read().splitlines()
    except OSError:
        return []
    kept = []
    for line in lines:
        if not line.strip():
            continue
        domain = line.split("\t", 1)[0]
        if domain.startswith("#HttpOnly_"):
            domain = domain[len("#HttpOnly_"):]
        elif line.startswith("#"):
            continue   # 註解與標頭
        if "\t" in line and not _domain_matches(domain):
            kept.append(line)
    return kept


def save_cookies(cookies: list, path: str = None) -> int:
    """把擴充插件送來的 cookie 寫成 Netscape 格式，回傳寫入的 YouTube cookie 數量。"""
    path = path or config.COOKIE_PATH
    lines = []
    for cookie in cookies:
        if not isinstance(cookie, dict) or not cookie.get("name") or not cookie.get("domain"):
            continue
        if not _domain_matches(str(cookie["domain"])):
            continue
        try:
            lines.append(_cookie_line(cookie))
        except ValueError:
            continue   # 含有 tab / 換行的 cookie 無法寫成 Netscape 格式，略過
    if not lines:
        raise ValueError("沒有收到 YouTube 的 cookie，請先在瀏覽器登入 YouTube")

    content = ["# Netscape HTTP Cookie File", "# 由 Downloader 擴充插件匯出", ""]
    content += _existing_other_lines(path) + lines
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as file:
        file.write("\n".join(content) + "\n")
    os.replace(temporary, path)
    return len(lines)


def has_login_cookie(cookies: list) -> bool:
    names = {c.get("name") for c in cookies if isinstance(c, dict) and _domain_matches(str(c.get("domain", "")))}
    return bool(names & {"SID", "__Secure-3PSID", "SAPISID", "__Secure-3PAPISID", "LOGIN_INFO"})


# --- HTTP ---

class _Handler(BaseHTTPRequestHandler):
    server_version = "Downloader"

    def log_message(self, format, *args):   # 不要印到 stderr（打包後沒有主控台）
        pass

    def _origin(self):
        return self.headers.get("Origin", "")

    def _allowed(self) -> bool:
        port = self.server.server_port
        if self.headers.get("Host", "") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        return self._origin().startswith(ALLOWED_ORIGIN_PREFIXES)

    def _reply(self, status: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if self._origin().startswith(ALLOWED_ORIGIN_PREFIXES):
            self.send_header("Access-Control-Allow-Origin", self._origin())
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if not self._allowed():
            self._reply(403, {"ok": False, "error": "forbidden"})
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self._origin())
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        if not self._allowed():
            self._reply(403, {"ok": False, "error": "forbidden"})
            return
        parsed = urlparse(self.path)
        if parsed.path == "/ping":
            self._reply(200, {"ok": True, "app": "Downloader", "cookie": config.cookie_status()})
        elif parsed.path == "/send_url":
            url = (parse_qs(parsed.query).get("url") or [""])[0].strip()
            if not url.startswith(("https://", "http://")) or len(url) > 4096:
                self._reply(400, {"ok": False, "error": "網址不正確"})
                return
            self.server.callbacks["url"](url)
            self._reply(200, {"ok": True})
        else:
            self._reply(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if not self._allowed():
            self._reply(403, {"ok": False, "error": "forbidden"})
            return
        if urlparse(self.path).path != "/cookies":
            self._reply(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("資料大小不正確")
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            cookies = data.get("cookies") if isinstance(data, dict) else None
            if not isinstance(cookies, list):
                raise ValueError("資料格式不正確")
            count = save_cookies(cookies)
            logged_in = has_login_cookie(cookies)
        except (ValueError, KeyError, OSError) as error:
            _log(f"擴充插件匯入 cookie 失敗: {error}")
            self._reply(400, {"ok": False, "error": str(error)})
            return
        _log(f"擴充插件匯入 cookie：{count} 筆，{'已登入' if logged_in else '未偵測到登入'}")
        self.server.callbacks["cookies"](count, logged_in)
        self._reply(200, {"ok": True, "count": count, "logged_in": logged_in})


class LocalServer:
    """在背景執行緒執行；on_url(url) / on_cookies(count, logged_in) 由背景執行緒呼叫。"""

    def __init__(self, on_url, on_cookies, port: int = PORT):
        self.port = port
        self._server = None
        self._callbacks = {"url": on_url, "cookies": on_cookies}

    def start(self) -> bool:
        try:
            self._server = ThreadingHTTPServer((HOST, self.port), _Handler)
        except OSError as error:
            _log(f"本機接收端無法啟動（連接埠 {self.port} 被占用？）: {error}")
            return False
        self.port = self._server.server_port   # port=0 時為系統分配的連接埠
        self._server.daemon_threads = True
        self._server.callbacks = self._callbacks
        threading.Thread(target=self._server.serve_forever, name="LocalServer", daemon=True).start()
        _log(f"本機接收端已啟動：http://{HOST}:{self.port}")
        return True

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
