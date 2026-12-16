import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from yt_dlp import YoutubeDL
from yt_dlp.downloader import get_suitable_downloader
from yt_dlp.downloader.dash import DashSegmentsFD
from yt_dlp.downloader.hls import HlsFD
from yt_dlp.downloader.http import HttpFD
from yt_dlp.networking import Request

from .errors import Stop, guard


def check_http_size(progress):
    # HttpFD counts bytes read from the network. A short disk write can still leave playable media.
    if progress["status"] != "finished":
        return
    if progress["info_dict"].get("protocol") not in ("http", "https"):
        return
    received = progress.get("downloaded_bytes")
    if received is not None and Path(progress["filename"]).stat().st_size != received:
        raise Stop(1, "transfer_truncated")


def guard_body(data):
    text = data[:65536].decode("utf-8", "ignore").strip()
    if re.search(
        r"(?i)<title[^>]*>[^<]*(?:captcha|verify you|sign in|log in|登录|验证|风控)"
        r"|验证码中间页|challenge_required|/accounts/login/\?next=",
        text,
    ):
        raise Stop(42, "server_challenge")
    if text.startswith("{"):
        try:
            payload = json.loads(data)
        except (ValueError, UnicodeError):
            return
        if isinstance(payload, dict):
            code = payload.get("status_code", payload.get("code"))
            if str(code) in {"-101", "-352", "-412"}:
                raise Stop(42, "server_challenge")
            for key in ("error", "message", "msg", "status_msg", "errMsg"):
                guard(payload.get(key, ""), code if isinstance(code, int) else None)


class Logger:
    def __init__(self):
        self.skipped = False

    def debug(self, message):
        pass

    def warning(self, message):
        guard(message)
        if "delegated to ffmpeg" in message.lower():
            raise Stop(2, "external_transfer_forbidden")
        if re.search(r"skip.*fragment|fragment.*skip", message, re.I):
            self.skipped = True

    error = warning


class IntakeDL(YoutubeDL):
    def __init__(self, opts, auto_init=False):
        self.audit_log = Logger()
        runtimes = {key: {} for key in ("deno", "node") if shutil.which(key)}
        super().__init__(
            {
                **opts,
                "quiet": True,
                "noprogress": True,
                "logger": self.audit_log,
                "cachedir": False,
                "retries": 0,
                "fragment_retries": 0,
                "extractor_retries": 0,
                "file_access_retries": 0,
                "concurrent_fragment_downloads": 1,
                "skip_unavailable_fragments": False,
                "socket_timeout": 25,
                "extract_flat": "in_playlist",
                "noplaylist": True,
                "playlistend": 100,
                "js_runtimes": runtimes,
                "external_downloader": {"default": "native"},
                "hls_prefer_native": True,
                "check_formats": False,
                "cookiefile": None,
                "cookiesfrombrowser": None,
            },
            auto_init=auto_init,
        )
        self.add_progress_hook(check_http_size)

    def urlopen(self, req):
        url = req if isinstance(req, str) else req.url
        if urlsplit(url).scheme not in ("http", "https"):
            raise Stop(2, "unsupported_protocol")
        try:
            response = super().urlopen(req)
        except Exception as exc:
            guard(exc, getattr(exc, "status", None))
            raise
        guard(status=response.status)
        if re.search(r"/(?:login|captcha|challenge)(?:/|\?|$)", urlsplit(response.url).path, re.I):
            response.close()
            raise Stop(42, "server_challenge")
        if re.search("html|json", response.headers.get("Content-Type", ""), re.I):
            read = response.read

            def checked_read(*args, **kwargs):
                data = read(*args, **kwargs)
                guard_body(data)
                return data

            response.read = checked_read
        return response

    def text(self, url):
        with self.urlopen(url) as response:
            return response.read(4_000_000).decode("utf-8", "replace")

    def transfer(self, path, info):
        if info.get("is_live") or info.get("has_drm"):
            raise Stop(2, "drm_or_live")
        info = dict(info)
        downloader = get_suitable_downloader(info, self.params)
        if downloader not in (HttpFD, HlsFD, DashSegmentsFD):
            raise Stop(2, "external_transfer_forbidden")
        if downloader == HlsFD:
            playlist = info.get("hls_media_playlist_data")
            if not playlist:
                with self.urlopen(
                    Request(info["url"], headers=info.get("http_headers") or {})
                ) as response:
                    playlist = response.read().decode("utf-8-sig")
                    info["url"] = response.url
            if "#EXT-X-ENDLIST" not in playlist or not HlsFD.can_download(playlist, info, False):
                raise Stop(2, "unsupported_hls")
            info["hls_media_playlist_data"] = playlist
        success, _ = self.dl(str(path), info)
        if not success:
            raise Stop(1, "transfer_failed")

    def file(self, path, url, headers=None):
        with self.urlopen(Request(url, headers=headers or {})) as response:
            with path.open("xb") as output:
                shutil.copyfileobj(response, output)
            size = response.headers.get("Content-Length")
            if (
                size
                and not response.headers.get("Content-Encoding")
                and path.stat().st_size != int(size)
            ):
                raise Stop(1, "transfer_truncated")
