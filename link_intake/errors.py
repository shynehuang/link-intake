import re


class Stop(BaseException):
    """Cross extractor catch-and-retry blocks without leaking the upstream message."""

    def __init__(self, code, reason, **details):
        self.code = code
        self.reason = reason
        self.details = details
        super().__init__(reason)


def guard(message="", status=None):
    text = str(message)
    if re.search(r"人机验证|验证码|captcha|风控", text, re.I):
        raise Stop(42, "server_challenge")
    if status in (429, 408, 500, 502, 503, 504) or re.search(
        r"\b429\b|HTTP (?:Error )?50[0234]|too many requests|rate.limit|temporarily unavailable"
        r"|限流|过于频繁|请求频繁|过一会儿再试",
        text,
        re.I,
    ):
        raise Stop(43, "upstream_backoff")
    if status in (401, 403, 412) or re.search(
        r"HTTP (?:Error )?(?:401|403|412)|captcha|not a bot|sign in to|login required"
        r"|log in to|requires? login|could not authenticate|verify you|challenge_required"
        r"|验证码|验证你|人机验证|风控|安全验证|需要登录|要求登录|请先登录|登录后|登录过期|重新登录",
        text,
        re.I,
    ):
        raise Stop(42, "server_challenge")


def upstream_error(exc):
    if isinstance(exc, Stop):
        return exc
    guard(exc, getattr(exc, "status", None))
    if isinstance(exc, TimeoutError) or re.search(r"timed out|connection reset", str(exc), re.I):
        return Stop(43, "upstream_timeout")
    return Stop(1, "media_request_failed")
