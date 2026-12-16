"""解析与下载核心（与界面无关，通过回调汇报状态）。"""
from concurrent.futures import ThreadPoolExecutor

from . import extractors
from link_intake.auth import credentials
from link_intake.transport import IntakeDL


def new_ydl(opts, url, mode="auto"):
    cookies, source = credentials(url, mode)
    ydl = IntakeDL(opts, auto_init=False)
    extractors.register(ydl)
    for cookie in cookies:
        ydl.cookiejar.set_cookie(cookie)
    ydl.auth_source = source
    return ydl


def extract(ydl, url):
    return ydl.extract_info(url, download=False)


class Parser:
    """按提交顺序返回所有完整结果及待选条目，最后发出完成信号。"""

    def __init__(self, ydl):
        self.ydl = ydl

    def submit(self, url, on_result, on_error, on_expand=None, *, on_done):
        def run():
            try:
                self._run(url, on_result, on_expand)
            except Exception as exc:
                on_error(url, exc)
            finally:
                on_done()

        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="parse") as pool:
            return pool.submit(run)

    def _run(self, url, on_result, on_expand):
        info = extract(self.ydl, url)
        if info.get('_type') in ('playlist', 'multi_video'):
            entries = [entry for entry in (info.get('entries') or []) if entry]
            refs = []
            for entry in entries:
                if entry.get('formats') or (entry.get('url') and entry.get('_type', 'video') == 'video'):
                    on_result(url, entry)
                elif entry.get('url'):
                    refs.append(entry)
            if on_expand:
                on_expand(url, refs)
            return
        on_result(url, info)


def gallery_items(info):
    """图文的每张图（选图片的网格用）：[{'i': 第几张（从 1 起）, 'thumb': 小图地址, 'url': 原图, 'headers': 请求头,
    'live': 有没有实况视频, 'width', 'height'}]"""
    out = []
    for i, img in enumerate((info or {}).get('vd_gallery') or [], 1):
        out.append({'i': i, 'thumb': img.get('thumb') or img['url'], 'url': img['url'],
                    'headers': img.get('http_headers') or info.get('http_headers') or {},
                    'live': bool((img.get('live') or {}).get('url')),
                    'width': img.get('width') or 0, 'height': img.get('height') or 0})
    return out


def gallery_files(info, with_live=True, pick=None, codec_pref='compat'):
    """图文要下载的文件：[(第几张, [地址, 备用地址…], 请求头, 扩展名, 是不是实况视频)]。
    pick：只要这几张（第几张，从 1 起）；None = 全部。codec_pref：实况有 H.264 版本时，看重兼容就用它，否则用原片"""
    from link_intake.selection import validate_pick

    out = []
    pick = validate_pick(pick, len(info.get('vd_gallery') or []))
    for i, img in enumerate((info or {}).get('vd_gallery') or [], 1):
        if pick is not None and i not in pick:
            continue
        headers = img.get('http_headers') or info.get('http_headers') or {}
        out.append((i, [img['url'], *(img.get('alt_urls') or [])], headers, img.get('ext') or 'jpg', False))
        live = img.get('live') or {}
        if with_live and live.get('url'):
            urls = [live['url'], *(live.get('alt_urls') or [])]
            if live.get('h264'):
                urls.insert(0 if codec_pref in ('compat', 'h264') else 1, live['h264'])
            out.append((i, urls, live.get('http_headers') or headers, live.get('ext') or 'mp4', True))
    return out
