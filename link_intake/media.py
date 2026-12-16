import copy
import html
import math
import re
import threading
from contextlib import contextmanager, nullcontext
from urllib.parse import urljoin, urlsplit

from .assets import AUDIO, IMAGES, SUBS, VIDEO, Job, local_tool
from .errors import Stop, upstream_error
from .routes import clean, route
from .selection import fingerprints, parse_pick, parse_section, selected_images, validate_pick


@contextmanager
def session(url, mode):
    from app.core import new_ydl
    from app.login_check import key_of
    from .auth import site_lock

    key = key_of(url)
    lock = site_lock("kuaishou.com" if key == "gifshow.com" else key)
    try:
        with lock if mode != "anonymous" else nullcontext(), new_ydl({}, url, mode) as ydl:
            yield ydl
    except Exception as exc:
        raise upstream_error(exc) from None


def parse(ydl, url, sniff=False):
    from app.core import Parser

    if (
        sniff
        and route(url)["platform"] == "web"
        and not re.search(r"\.(mp4|mp3|m3u8|mpd|webm)$", urlsplit(url).path, re.I)
    ):
        page = html.unescape(ydl.text(url)).replace("\\/", "/")
        if re.search(r"widevine|playready|fairplay|ContentProtection", page, re.I):
            raise Stop(2, "drm_or_live")
        candidates = re.findall(
            r"""["']([^"'<> \n]+\.(?:m3u8|mp4|mpd|webm|mp3)(?:\?[^"'<>\s]*)?)["']""", page, re.I
        )
        if candidates:
            url = urljoin(url, candidates[0])
    results, errors, expansions = [], [], []
    done = threading.Event()
    future = Parser(ydl).submit(
        url,
        lambda _, info: results.append(info),
        lambda _, exc: errors.append(exc),
        lambda _, refs: expansions.append(refs),
        on_done=done.set,
    )
    future.result()
    if not done.is_set():
        raise Stop(1, "incomplete_parse")
    if errors:
        raise upstream_error(errors[0])
    entries = results + [entry for refs in expansions for entry in refs]
    if not entries:
        raise Stop(1, "no_media")
    return entries, bool(expansions)


def number(value):
    if type(value) in (int, float) and math.isfinite(value) and value >= 0:
        return value
    return None


def describe(info, origin, ydl):
    result = dict(
        origin,
        title=clean(info.get("title")),
        author=clean(info.get("uploader") or info.get("channel")),
        duration=number(info.get("duration")),
        auth_source=ydl.auth_source,
        login_required=bool(origin["external"]),
    )
    if info.get("webpage_url"):
        link = route(info["webpage_url"])
        if link["platform"] == origin["platform"] and link["public_url"]:
            result["public_url"] = link["public_url"]
    if info.get("vd_gallery"):
        fingerprint, items = fingerprints(info)
        result.update(
            kind="gallery",
            fingerprint=fingerprint,
            items=[
                dict(
                    index=index,
                    fingerprint=items[index - 1],
                    width=number(image.get("width")),
                    height=number(image.get("height")),
                    live=bool((image.get("live") or {}).get("url")),
                )
                for index, image in enumerate(info["vd_gallery"], 1)
            ],
        )
    else:
        result["kind"] = "media" if info.get("formats") else "reference"
        result["options"] = [
            dict(
                quality=clean(fmt.get("format_id")),
                width=number(fmt.get("width")),
                height=number(fmt.get("height")),
                video=clean(fmt.get("vcodec")),
                audio=clean(fmt.get("acodec")),
                bytes=number(fmt.get("filesize") or fmt.get("filesize_approx")),
            )
            for fmt in info.get("formats", [])
            if not fmt.get("has_drm") and fmt.get("ext") != "mhtml"
        ]
        result["subtitles"] = bool(info.get("subtitles"))
        result["cover"] = bool(info.get("thumbnail"))
    return result


def inspect(url, args):
    origin = route(url)
    with session(url, args.auth_mode) as ydl:
        entries, collection = parse(ydl, url, args.sniff)
        return dict(
            origin,
            collection=collection or origin["collection"],
            items=[describe(entry, origin, ydl) for entry in entries],
        )


def select_format(ydl, info, quality):
    formats = [
        fmt for fmt in info.get("formats", []) if not fmt.get("has_drm") and fmt.get("ext") != "mhtml"
    ]
    if not formats or info.get("is_live") or info.get("has_drm"):
        raise Stop(2, "drm_live_or_unavailable")
    if quality == "best":
        spec = "bv*+ba/b/ba/bv"
    elif quality == "audio":
        spec = "ba/b"
    elif any(fmt.get("format_id") == quality for fmt in formats) and re.fullmatch(r"[\w.-]+", quality):
        spec = quality
        if any(fmt.get("format_id") == quality and fmt.get("acodec") == "none" for fmt in formats):
            spec = f"{quality}+ba/{quality}"
    elif re.fullmatch(r"\d{2,4}p?", quality):
        height = quality.rstrip("p")
        spec = f"bv*[height<={height}]+ba/b[height<={height}]"
    else:
        raise Stop(2, "invalid_quality")
    selected = ydl._select_formats(formats, ydl.build_format_selector(spec))
    if len(selected) != 1:
        raise Stop(2, "quality_unavailable")
    return selected[0].get("requested_formats") or selected


def local_media(inputs, target, section, precise, audio):
    args = ["-nostdin", "-xerror"]
    for path in inputs:
        if section and not precise:
            args.extend(("-ss", str(section[0])))
        if path != inputs[0]:
            args.extend(("-protocol_whitelist", "file,pipe"))
        args.extend(("-i", path))
    if section:
        if precise:
            args.extend(("-ss", str(section[0])))
        args.extend(("-t", str(section[1] - section[0])))
    if audio:
        args.extend(("-vn", "-c:a", "aac"))
    else:
        args.extend(("-map", "0:v:0", "-map", "1:a:0" if len(inputs) > 1 else "0:a?"))
        if section:
            args.extend(("-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac"))
        else:
            args.extend(("-c", "copy"))
    local_tool("ffmpeg", *args, "-map_metadata", "-1", target)


def extras(job, info, args):
    wanted = []
    if args.cover:
        wanted.append((job.expect("cover", 1, "jpg"), {"url": info.get("thumbnail")}))
    if args.subs:
        subtitles = info.get("subtitles") or {}
        languages = sorted(subtitles, key=lambda lang: not lang.startswith(("zh", "en")))
        track = next(
            (
                track
                for lang in languages
                if lang != "live_chat"
                for track in subtitles[lang]
                if track.get("ext") in SUBS
            ),
            {},
        )
        wanted.append((job.expect("subtitle", 1, track.get("ext", "vtt")), track))
    return wanted


def download(ydl, info, origin, args, output):
    source = describe(info, origin, ydl)
    source = {
        key: source[key]
        for key in ("platform", "public_url", "title", "author", "auth_source", "external")
    }
    source["authorization"] = "user_requested"
    job = Job(args, source)
    if output:
        job.target = output / job.job_id
    gallery = info.get("vd_gallery")
    if gallery:
        if args.section or args.quality != "best":
            raise Stop(2, "gallery_option_conflict")
        images = selected_images(info, args.pick, args.fingerprint)
        source["fingerprint"] = args.fingerprint
        files = []
        for index, urls, headers, extension, live in images:
            allowed = VIDEO if live else IMAGES
            if extension not in allowed:
                raise Stop(2, "unsupported_extension")
            files.append((job.expect("live" if live else "image", index, extension), urls[0], headers))
    else:
        if args.pick is not None or args.fingerprint:
            raise Stop(2, "not_a_gallery")
        formats = select_format(ydl, info, args.quality)
        audio = args.quality == "audio" or formats[0].get("vcodec") == "none"
        duration = args.section[1] - args.section[0] if args.section else number(info.get("duration"))
        extension = "m4a" if audio else "mp4" if args.section else "mkv"
        if not args.section and not audio and len(formats) == 1 and formats[0].get("ext") in VIDEO:
            extension = formats[0]["ext"]
        main = job.expect("audio" if audio else "video", 1, extension, duration)
    wanted = extras(job, info, args)

    def perform(stage, temp):
        if gallery:
            for name, url, headers in files:
                try:
                    ydl.file(temp / name, url, headers)
                    (temp / name).rename(stage / name)
                except Exception as exc:
                    problem = upstream_error(exc)
                    if problem.code == 43:
                        raise problem
        else:
            inputs = []
            for index, fmt in enumerate(formats):
                extension = fmt.get("ext")
                path = temp / f"stream-{index}.{extension if extension in VIDEO | AUDIO else 'bin'}"
                try:
                    ydl.transfer(path, dict(fmt, id=info.get("id"), title="media"))
                finally:
                    if ydl.audit_log.skipped:
                        job.manifest["issues"].append("missing_fragments")
                inputs.append(path)
            if (
                not args.section
                and not audio
                and len(inputs) == 1
                and inputs[0].suffix == (stage / main).suffix
            ):
                inputs[0].rename(stage / main)
            else:
                local_media(inputs, temp / main, args.section, args.precise, audio)
                (temp / main).rename(stage / main)
        for name, track in wanted:
            try:
                if track.get("data"):
                    (temp / name).write_text(track["data"], encoding="utf-8")
                elif track.get("url"):
                    ydl.file(
                        temp / name, track["url"], track.get("http_headers") or info.get("http_headers")
                    )
                else:
                    continue
                (temp / name).rename(stage / name)
            except Exception as exc:
                problem = upstream_error(exc)
                if problem.code == 43:
                    raise problem

    return job.run(perform)


def fetch(urls, args):
    from .paths import writable

    args.pick = parse_pick(args.pick)
    args.section = parse_section(args.section)
    if args.precise and not args.section:
        raise Stop(2, "section_required")
    if len(urls) > 1 and not args.batch:
        raise Stop(2, "batch_required")
    if len(urls) > 1 and args.pick is not None:
        raise Stop(2, "ambiguous_pick")
    jobs = []
    base = writable(args.out) if args.out and args.batch else None
    try:
        for url in urls:
            origin = route(url)
            if origin["collection"] and args.pick is None:
                raise Stop(2, "collection_pick_required")
            with session(url, args.auth_mode) as ydl:
                entries, collection = parse(ydl, url, args.sniff)
                options = copy.copy(args)
                if collection or origin["collection"] or len(entries) > 1:
                    choices = validate_pick(args.pick, len(entries))
                    if choices is None:
                        raise Stop(2, "collection_pick_required")
                    if len(choices) > 1 and not args.batch:
                        raise Stop(2, "batch_required")
                    entries = [entries[index - 1] for index in sorted(choices)]
                    options.pick = None
                for entry in entries:
                    if entry.get("_type") in ("url", "url_transparent"):
                        resolved, nested = parse(ydl, entry["url"])
                        if nested or len(resolved) != 1:
                            raise Stop(2, "nested_collection")
                        entry = resolved[0]
                    jobs.append(download(ydl, entry, origin, options, base))
    except Stop as exc:
        if not jobs:
            raise
        jobs.append(exc.details)
        raise Stop(
            exc.code if exc.code in (42, 43) else 6, exc.reason, state="partial", jobs=jobs
        ) from None
    if not args.batch:
        return jobs[0]
    return {"state": "complete" if all(job["complete"] for job in jobs) else "partial", "jobs": jobs}
