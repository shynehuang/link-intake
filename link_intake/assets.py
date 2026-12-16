import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from PIL import Image

from .errors import Stop, upstream_error
from .paths import desktop, writable
from .routes import clean

IMAGES = {"jpeg", "jpg", "png", "bmp", "webp", "gif", "avif", "tif", "tiff"}
AUDIO = {"aac", "mp3", "m4a", "flac", "wav", "ogg", "opus", "weba"}
VIDEO = {"mp4", "mov", "mkv", "webm", "avi", "m4v", "ts", "flv", "m2ts", "mpeg", "mpg", "m4s"}
SUBS = {"srt", "vtt", "ass", "ssa", "ttml", "json3", "lrc", "srv3"}
ROLES = {"video", "live", "image", "cover", "audio", "subtitle"}


def local_tool(tool, *args):
    result = subprocess.run(
        [tool, "-v", "error", "-protocol_whitelist", "file,pipe", *args],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=3600,
    )
    if result.returncode or result.stderr.strip():
        raise ValueError("invalid_media")
    return result.stdout


def probe(path, role, expected=None):
    if role in ("image", "cover"):
        with Image.open(path) as picture:
            picture.verify()
        with Image.open(path) as picture:
            for frame in range(getattr(picture, "n_frames", 1)):
                picture.seek(frame)
                picture.load()
            return dict(width=picture.width, height=picture.height, codec=picture.format, duration=None)
    if role == "subtitle":
        text = path.read_text(encoding="utf-8-sig")
        if not re.search(r"\d+:\d+.*-->|Dialogue:|<p\b.*?begin=|\"tStartMs\"|\[\d+:\d+|<p t=", text):
            raise ValueError("invalid_subtitle")
        return dict(width=None, height=None, duration=None, codec=path.suffix[1:])
    result = json.loads(local_tool("ffprobe", "-show_streams", "-show_format", "-of", "json", path))
    kind = "audio" if role == "audio" else "video"
    streams = [
        stream
        for stream in result["streams"]
        if stream.get("codec_type") == kind and not stream.get("disposition", {}).get("attached_pic")
    ]
    if not streams or not result["format"].get("format_name"):
        raise ValueError("missing_stream")
    stream = streams[0]
    duration = float(result["format"].get("duration") or stream.get("duration") or 0)
    if not math.isfinite(duration) or duration <= 0 or not stream.get("codec_name"):
        raise ValueError("invalid_stream")
    if expected and duration < float(expected) - min(1, float(expected) * 0.05):
        raise ValueError("truncated")
    local_tool(
        "ffmpeg", "-nostdin", "-xerror", "-i", path, "-map", "0:v?", "-map", "0:a?", "-f", "null", "-"
    )
    return dict(
        width=stream.get("width"),
        height=stream.get("height"),
        duration=duration,
        codec=stream["codec_name"],
        container=result["format"]["format_name"],
    )


def check_asset(root, item):
    name = item["path"]
    role = item["role"]
    index = item["original_index"]
    if (
        role not in ROLES
        or not isinstance(index, int)
        or index <= 0
        or Path(name).name != name
        or not name
        or ":" in name
        or name != clean(name)
    ):
        raise Stop(2, "invalid_manifest_entry")
    path = root / name
    if path.resolve() != path or not path.is_file():
        return None, "missing"
    try:
        details = probe(path, role, item.get("expected_duration"))
        with path.open("rb") as source:
            checksum = hashlib.file_digest(source, "sha256").hexdigest()
        if item.get("sha256") not in (None, checksum):
            return None, "changed"
        return dict(details, sha256=checksum, size=path.stat().st_size), None
    except FileNotFoundError:
        raise Stop(1, "tool_missing") from None
    except (OSError, ValueError, KeyError, SyntaxError, EOFError, subprocess.SubprocessError):
        return None, "decode_failed"


def audit(root, manifest):
    assets = []
    missing = []
    expected = manifest["expected"]
    if not expected or not isinstance(expected, list):
        raise Stop(2, "empty_manifest")
    for item in expected:
        info, problem = check_asset(root, item)
        descriptor = {field: item[field] for field in ("role", "original_index", "path")}
        if not problem:
            item["sha256"] = info["sha256"]
            assets.append(dict(descriptor, asset_id=item["asset_id"], **info))
        if problem:
            missing.append(dict(descriptor, reason=problem))
    for note in manifest.get("issues", []):
        if note not in {"missing_fragments", "download_failed", "batch_incomplete", "interrupted"}:
            raise Stop(2, "invalid_issue")
        missing.append({"reason": note})
    note = str(manifest.get("task", {}).get("note", ""))
    if re.search(
        r"(?:缺|跳过|略过|丢|skipp|miss).*?(?:片|fragment|segment)|分片.*?(?:缺|跳过|失败)"
        r"|小段视频.*已跳过|服务器上缺了|直播中断",
        note,
        re.I,
    ):
        if {"reason": "missing_fragments"} not in missing:
            missing.append({"reason": "missing_fragments"})
    if manifest.get("subs_required") and not any(item["role"] == "subtitle" for item in expected):
        missing.append({"reason": "missing", "role": "subtitle"})
    if not any(item["role"] in ("image", "video", "audio") for item in expected):
        missing.append({"reason": "missing_primary_media"})
    status = "complete" if not missing else "partial" if assets else "failed"
    return {"state": status, "complete": not missing, "assets": assets, "missing": missing}


def verify(target):
    path = Path(target).resolve()
    if path.is_dir():
        path /= "manifest.json"
    if (
        path.name != "manifest.json"
        or path.resolve() != path
        or path.is_relative_to(desktop().resolve())
    ):
        raise Stop(2, "invalid_manifest")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest["schema_version"] != 1:
            raise Stop(2, "unsupported_schema")
        seen = set()
        for item in manifest["expected"]:
            if not re.fullmatch(r"[0-9a-f]{32}-\d+", item["asset_id"]):
                raise Stop(2, "invalid_asset_id")
            if item["path"].casefold() in seen:
                raise Stop(2, "duplicate_asset")
            seen.add(item["path"].casefold())
        return audit(path.parent, manifest)
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        raise Stop(2, "invalid_manifest") from None


class Job:
    def __init__(self, args, source):
        self.job_id = uuid.uuid4().hex
        base = (
            Path.home() / "Documents" / "media-library"
            if args.dest == "library"
            else Path.home() / "Documents" / "media-inbox"
        )
        self.target = writable(args.out or base / self.job_id)
        self.manifest = dict(
            schema_version=1,
            job_id=self.job_id,
            source=source,
            expected=[],
            issues=[],
            subs_required=getattr(args, "subs", False),
        )

    def expect(self, role, index, extension, duration=None, title=""):
        sequence = len(self.manifest["expected"]) + 1
        name = f"{sequence:03d}-{role}-{index}"
        label = re.sub(r'[<>:"/\\|?*]', "_", clean(title))[:60].strip(" .")
        if label:
            name += "-" + label
        name += "." + extension
        self.manifest["expected"].append(
            dict(
                asset_id=f"{self.job_id}-{sequence}",
                path=name,
                role=role,
                original_index=index,
                expected_duration=duration,
            )
        )
        return name

    def run(self, download):
        if self.target.exists() and (not self.target.is_dir() or any(self.target.iterdir())):
            raise Stop(2, "output_not_empty")
        self.target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.target.parent, prefix=".intake-") as temp:
            stage = Path(temp) / "output"
            stage.mkdir()
            failure = None
            try:
                download(stage, Path(temp))
            except (Stop, Exception) as exc:
                try:
                    failure = upstream_error(exc)
                except Stop as hard_stop:
                    failure = hard_stop
                if not self.manifest["expected"]:
                    raise failure
                self.manifest["issues"].append(
                    "interrupted" if failure.code in (42, 43) else "download_failed"
                )
            report = audit(stage, self.manifest)
            if not report["assets"]:
                raise Stop(
                    failure.code if failure else 1,
                    failure.reason if failure else "verification_failed",
                    missing=report["missing"],
                )
            for missing in report["missing"]:
                if missing.get("path") and missing["reason"] in ("decode_failed", "changed"):
                    (stage / missing["path"]).unlink(missing_ok=True)
            self.manifest.update(report)
            (stage / "manifest.json").write_text(
                json.dumps(self.manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8",
            )
            if self.target.exists():
                self.target.rmdir()
            stage.rename(self.target)
            report.update(job_id=self.job_id, manifest="manifest.json")
            if failure and failure.code in (42, 43):
                raise Stop(failure.code, failure.reason, **report)
            return report


def import_files(args):
    source = dict(platform=clean(args.platform), title=clean(args.title), authorization="user_provided")
    job = Job(args, source)
    files = []
    for index, value in enumerate(args.files, 1):
        path = Path(value).resolve()
        extension = path.suffix[1:].lower()
        if not path.is_file() or path.is_relative_to(desktop().resolve()):
            raise Stop(2, "invalid_input_file")
        role = next(
            (
                role
                for role, allowed in (
                    ("image", IMAGES),
                    ("audio", AUDIO),
                    ("video", VIDEO),
                    ("subtitle", SUBS),
                )
                if extension in allowed
            ),
            None,
        )
        if role is None:
            raise Stop(2, "unsupported_media")
        files.append((path, job.expect(role, index, extension, title=path.stem)))

    def copy(stage, temp):
        for path, name in files:
            shutil.copyfile(path, stage / name)

    return job.run(copy)
