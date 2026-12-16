import getpass
import re
from urllib.parse import parse_qs, unquote, urlsplit

from .errors import Stop

DOMAINS = {
    "cloud": (
        "pan.baidu.com",
        "pan.quark.cn",
        "alipan.com",
        "aliyundrive.com",
        "123pan.com",
        "123865.com",
        "drive.google.com",
        "mega.nz",
        "pikpak.me",
        "mypikpak.com",
        "cloud.189.cn",
        "pan.xunlei.com",
        "pan.uc.cn",
        "115.com",
        "lanzou.com",
        "dropbox.com",
        "1drv.ms",
        "onedrive.live.com",
        "weiyun.com",
    ),
    "telegram": ("t.me", "telegram.me", "web.telegram.org"),
    "weixin_channels": ("weixin.qq.com",),
    "douyin": ("douyin.com", "iesdouyin.com"),
    "kuaishou": ("kuaishou.com", "gifshow.com"),
    "xiaohongshu": ("xiaohongshu.com", "xhslink.com", "xhslink.cn"),
    "bilibili": ("bilibili.com", "b23.tv", "bili2233.cn", "bilibili.tv"),
    "youtube": ("youtube.com", "youtu.be"),
    "x": ("twitter.com", "x.com", "t.co"),
    "instagram": ("instagram.com",),
    "tiktok": ("tiktok.com",),
}
LINK = re.compile(r"""(?:https?://|magnet:\?|tg://)[^\s<>"'，。；！？、【】「」（）]+""", re.I)
PRIVATE = re.compile(
    r"(?i)https?[:/]|www\.|[a-z]:[\\/]|\\\\|/users/|/home/|@|(?<!\d)1[3-9]\d{9}(?!\d)"
    r"|cookie|token|auth[_-]?key|authorization|bearer|password|secret|signature|sessdata|headers?"
    r"|提取码|访问码|密码|密钥|口令|(?:^|\W)(?:eid|pwd|sig|key|auth|sessionid)\s*[:=]"
    r"|[a-z0-9_-]{36,}|\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b"
)


def clean(value):
    text = " ".join(unquote(str(value or "")).split())[:240]
    if PRIVATE.search(text) or getpass.getuser().casefold() in text.casefold():
        return ""
    return text


def links(text):
    values = list(dict.fromkeys(match.rstrip(".,;:!?)】]") for match in LINK.findall(text)))
    if not values:
        raise Stop(2, "no_link")
    return values


def uses_yuanbao(url):
    parts = urlsplit(url)
    return (
        parts.hostname == "weixin.qq.com"
        and parts.path.startswith("/sph/")
        or parts.hostname == "channels.weixin.qq.com"
        and "id" in parse_qs(parts.query)
    )


def platform_for(host):
    for name, domains in DOMAINS.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return name
    return "web"


def canonical(platform, host, path, query):
    if (
        platform == "web"
        and host == "interactive-examples.mdn.mozilla.net"
        and re.fullmatch(r"/media/cc0-videos/[a-z0-9_-]+\.(?:mp4|webm)", path)
    ):
        return "https://" + host + path
    if platform == "youtube":
        code = query.get("v", [""])[0]
        if host == "youtu.be" or path.startswith(("/shorts/", "/live/", "/embed/")):
            code = path.rstrip("/").split("/")[-1]
        if re.fullmatch(r"[\w-]{11}", code, re.ASCII):
            return f"https://www.youtube.com/watch?v={code}"
    if platform == "weixin_channels":
        code = path[5:] if path.startswith("/sph/") else query.get("id", [""])[0]
        if re.fullmatch(r"[\w-]{1,32}/?", code, re.ASCII):
            return f"https://weixin.qq.com/sph/{code.rstrip('/')}"
    patterns = {
        "bilibili": (r"/video/((?:BV\w+|av\d+))", "www.bilibili.com/video/"),
        "douyin": (r"/((?:video|note|mix|playlet)/\d+)", "www.douyin.com/"),
        "kuaishou": (r"/short-video/([\w-]+)", "www.kuaishou.com/short-video/"),
        "xiaohongshu": (r"/(?:explore|discovery/item)/([a-f0-9]+)", "www.xiaohongshu.com/explore/"),
        "x": (r"/[^/]+/status/(\d+)", "x.com/i/status/"),
        "instagram": (r"/((?:p|reel)/[\w-]+)", "www.instagram.com/"),
        "tiktok": (r"/[^/]+/(?:video|photo)/(\d+)", "www.tiktok.com/player/v1/"),
    }
    if platform in patterns:
        pattern, prefix = patterns[platform]
        match = re.match(pattern + r"(?:/|$)", path, re.ASCII)
        if match and clean(match[1]):
            suffix = ""
            if platform == "bilibili" and query.get("p", [""])[0].isdigit():
                suffix = "?p=" + query["p"][0]
            return "https://" + prefix + match[1] + suffix
    return None


def route(url):
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise Stop(2, "invalid_url") from None
    if parts.scheme in ("magnet", "tg"):
        platform = "magnet" if parts.scheme == "magnet" else "telegram"
    elif not host or parts.scheme not in ("http", "https") or parts.username is not None:
        raise Stop(2, "invalid_url")
    else:
        platform = platform_for(host)
    path = parts.path
    query = parse_qs(parts.query)
    if platform == "weixin_channels" and not (
        host == "channels.weixin.qq.com" or path.startswith("/sph/")
    ):
        platform = "web"
    collection = (
        platform == "bilibili"
        and (
            host == "space.bilibili.com"
            or path.startswith(("/list/", "/medialist/", "/festival/", "/bangumi/season/"))
        )
        or platform == "youtube"
        and path.startswith(("/playlist", "/channel/", "/@"))
        or platform == "douyin"
        and path.startswith(("/mix/", "/playlet/", "/collection/"))
    )
    action = "import" if platform in ("telegram", "magnet", "cloud") else "inspect"
    return {
        "platform": platform,
        "route": action,
        "collection": collection,
        "public_url": canonical(platform, host, path, query),
        "external": "yuanbao" if uses_yuanbao(url) else None,
    }
