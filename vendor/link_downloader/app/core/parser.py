"""解析"""
from concurrent.futures import ThreadPoolExecutor

from .. import core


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
        info = core.extract(self.ydl, url)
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
