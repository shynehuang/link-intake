"""解析重试和媒体信息整理。"""


def extract(ydl, url):
    return ydl.extract_info(url, download=False)
