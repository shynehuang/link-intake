import hashlib
import json
import re
from urllib.parse import parse_qsl, urlsplit

from .errors import Stop


def validate_pick(pick, count=None):
    if pick is None:
        return None
    if (
        not pick
        or any(
            type(index) is not int or index < 1 or count is not None and index > count for index in pick
        )
        or len(set(pick)) != len(pick)
    ):
        raise Stop(2, "invalid_pick")
    return set(pick)


def parse_pick(value):
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{1,6}(,[0-9]{1,6})*", value):
        raise Stop(2, "invalid_pick")
    values = list(map(int, value.split(",")))
    validate_pick(values)
    return values


def identity(url):
    parts = urlsplit(url or "")
    stable = [
        (key, value)
        for key, value in parse_qsl(parts.query)
        if not re.search("token|sign|expires|auth|timestamp|^ts$|^eid$|^x-amz-", key, re.I)
    ]
    return parts.hostname, parts.path, sorted(stable)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fingerprints(info):
    items = [
        digest(
            [
                info.get("id"),
                image.get("id"),
                identity(image["url"]),
                image.get("width"),
                image.get("height"),
                identity((image.get("live") or {}).get("url")),
            ]
        )
        for image in info["vd_gallery"]
    ]
    return digest(items), items


def selected_images(info, pick, expected):
    from app.core import gallery_files

    validate_pick(pick, len(info["vd_gallery"]))
    actual, _ = fingerprints(info)
    if actual != expected:
        raise Stop(2, "inspect_again" if expected else "fingerprint_required")
    return gallery_files(info, pick=pick)


def parse_section(value):
    if value is None:
        return None
    if not re.fullmatch(r"(?:\d{1,5}:){0,2}\d{1,5}(?:\.\d+)?-(?:\d{1,5}:){0,2}\d{1,5}(?:\.\d+)?", value):
        raise Stop(2, "invalid_section")

    def seconds(text):
        fields = list(map(float, text.split(":")))
        if any(field >= 60 for field in fields[1:]):
            raise Stop(2, "invalid_section")
        return sum(field * 60**position for position, field in enumerate(reversed(fields)))

    start, end = map(seconds, value.split("-"))
    if start >= end:
        raise Stop(2, "invalid_section")
    return start, end
