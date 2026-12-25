import re
import urllib.parse
# 主域名: (名字, 这些域名的 Cookie 都属于它, 主域名上有其中一条就说明登录过的 Cookie)
SITES = {
    # YouTube 的登录在 google.com 上完成，再跳回 youtube.com：两个域名的 Cookie 都要
    'youtube.com': ('YouTube', ('youtube.com', 'google.com'), ('LOGIN_INFO', 'SAPISID', '__Secure-3PAPISID')),
    'tiktok.com': ('TikTok', ('tiktok.com',), ('sessionid',)),
    'x.com': ('X', ('x.com', 'twitter.com'), ('auth_token',)),
    'instagram.com': ('Instagram', ('instagram.com',), ('sessionid',)),
    'vimeo.com': ('Vimeo', ('vimeo.com',), ('vimeo',)),
    'facebook.com': ('Facebook', ('facebook.com',), ('c_user',)),
    'twitch.tv': ('Twitch', ('twitch.tv',), ('auth-token',)),
    'nicovideo.jp': ('niconico', ('nicovideo.jp',), ('user_session',)),
    'weibo.com': ('微博', ('weibo.com', 'weibo.cn', 'sina.com.cn'), ('SUB',)),
    'xiaohongshu.com': ('小红书', ('xiaohongshu.com',), ('web_session',)),
    'douyin.com': ('抖音', ('douyin.com',), ('sessionid',)),
    'reddit.com': ('Reddit', ('reddit.com',), ('reddit_session',)),
    # 微信视频号要借腾讯元宝的网页来解析（extractors.WeixinChannelsIE）
    'tencent.com': ('腾讯元宝', ('tencent.com',), ('hy_token',)),
    'bilibili.com': ('B站', ('bilibili.com',), ('SESSDATA',)),
}
# 不用登录、或者没有单独处理登录的网站：只是为了说话时用它的名字
_NAMES = {'kuaishou.com': '快手', 'pinterest.com': 'Pinterest', 'threads.net': 'Threads', 'threads.com': 'Threads', 'zhihu.com': '知乎',
          'baidu.com': '百度', 'ixigua.com': '西瓜视频', 'acfun.cn': 'AcFun', 'dailymotion.com': 'Dailymotion', 'pixiv.net': 'pixiv',
          'soundcloud.com': 'SoundCloud', 'google.com': '谷歌', 'bsky.app': 'Bluesky', 'tumblr.com': 'Tumblr', 'qq.com': 'QQ'}
_SHORT = {'youtu.be': 'youtube.com', 'b23.tv': 'bilibili.com', 'bili2233.cn': 'bilibili.com', 'bilibili.tv': 'bilibili.com',
          'fb.watch': 'facebook.com', 'redd.it': 'reddit.com', 't.co': 'x.com', 't.cn': 'weibo.com',
          'xhslink.com': 'xiaohongshu.com', 'xhslink.cn': 'xiaohongshu.com', 'rednote.com': 'xiaohongshu.com'}
_CHANNELS_RE = re.compile(r'https?://(?:weixin\.qq\.com/sph/|channels\.weixin\.qq\.com/)', re.I)
# 两段式的公共后缀（a.example.co.uk 的主域名是 example.co.uk，不是 co.uk）
_SUFFIX2 = {'co.uk', 'org.uk', 'ac.uk', 'com.cn', 'net.cn', 'org.cn', 'gov.cn', 'edu.cn', 'com.hk', 'com.tw', 'co.jp', 'ne.jp', 'or.jp',
            'co.kr', 'com.au', 'com.br', 'com.sg', 'co.in', 'com.mx', 'com.tr', 'com.ru'}

def main_domain(host):
    """www.m.example.com → example.com"""
    parts = (host or '').lower().strip('.').split('.')
    if len(parts) >= 3 and '.'.join(parts[-2:]) in _SUFFIX2:
        return '.'.join(parts[-3:])
    return '.'.join(parts[-2:]) if len(parts) >= 2 else (host or '').lower()


def match(host, domain):
    host = (host or '').lower().lstrip('.')
    return host == domain or host.endswith('.' + domain)


# 汽水音乐的分享网页在抖音的域名下面，可是它不用登录，也没有登录的地方
QISHUI = ('qishui.douyin.com', 'music.douyin.com')


def key_of(url):
    """链接 → 网站的主域名（短链接、x.com / twitter.com 算成同一个；视频号算腾讯元宝）。不用登录的（汽水音乐）是空的"""
    if _CHANNELS_RE.match(url or ''):
        return 'tencent.com'
    try:
        host = (urllib.parse.urlsplit(url or '').hostname or '').lower()
    except ValueError:
        return ''
    return '' if host in QISHUI else host_key(host)


# 同一个主域名下的别名和短链只用于判断归属，不放宽发送 Cookie 的域名限制。
ALIASES = {**_SHORT, **{d: key for key, (_, domains, _) in SITES.items() for d in domains if d not in (key, 'google.com')}}


def host_key(host):
    key = main_domain(host)
    return ALIASES.get(key, key)


def name_of(key):
    return SITES[key][0] if key in SITES else _NAMES.get(key, key)


def of_site(key, cookies):
    domains = SITES[key][1] if key in SITES else (key,)
    return [c for c in cookies if any(match(c.domain, d) for d in domains)]


def login_cookies(key, cookies):
    """主域名上、没过期的「已登录」Cookie。认不出来的网站返回空的"""
    names = SITES[key][2] if key in SITES else ()
    return [c for c in cookies if c.name in names and c.value and match(c.domain, key) and not c.is_expired()]
