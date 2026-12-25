"""创建下载会话，选择连接，处理分片超时。"""
from .. import extractors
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
