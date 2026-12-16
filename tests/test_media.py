import errno
import io
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import pytest
from yt_dlp.downloader.http import HttpFD
from yt_dlp.networking import Response

from link_intake import auth, media
from link_intake.assets import verify
from link_intake.cli import main
from link_intake.paths import desktop
from link_intake.transport import IntakeDL


@pytest.mark.parametrize("fault", ["early_eof", "short_write", "disk_full"])
def test_interrupted_http_is_not_published(monkeypatch, tmp_path, capsys, fault):
    # Even a decodable file can be incomplete. Simulate losing only its last padding byte.
    sample = tmp_path / "sample.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=32x32:d=1", "-c:v", "libx264", sample],
        check=True,
    )
    data = sample.read_bytes() + b"\x00\x00\x00\x10free12345678"
    url = "https://example.invalid/fixture.mp4"
    fmt = dict(url=url, format_id="mp4", ext="mp4", vcodec="h264", acodec="none")
    monkeypatch.setattr(media, "parse", lambda *_: ([dict(id="fixture", formats=[fmt])], False))
    body = data[:-1] if fault == "early_eof" else data
    response = Response(io.BytesIO(body), url, {"Content-Length": str(len(data))})
    request = Mock(return_value=response)
    monkeypatch.setattr(IntakeDL, "urlopen", request)

    class LimitedWriter(io.BufferedWriter):
        def write(self, block):
            if self.tell() + len(block) == len(data):
                if fault == "disk_full":
                    raise OSError(errno.ENOSPC, "full")
                return super().write(block[:-1])
            return super().write(block)

    def open_stream(self, path, mode):
        return LimitedWriter(io.FileIO(path, mode)), path

    if fault != "early_eof":
        monkeypatch.setattr(HttpFD, "sanitize_open", open_stream)

    target = tmp_path / "out"
    with response:
        code = main(["fetch", url, "--auth-mode", "anonymous", "--out", str(target), "--json"])
    result = json.loads(capsys.readouterr().out)
    request.assert_called_once()
    assert code == 1 and result["state"] == "failed"
    if fault == "short_write":
        assert result["reason"] == "transfer_truncated"
    assert not target.exists() and not list(tmp_path.glob(".intake-*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_authenticated_local_clip(monkeypatch, tmp_path, capsys):
    from app import secure_store

    original = tmp_path / "fixture.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=160x90:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            original,
        ],
        check=True,
    )
    blob = secure_store.dpapi(b".bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\tisolated-fixture\n", True)
    file = auth.site_file(desktop(), "bilibili.com")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(secure_store.MAGIC + blob)
    calls = []
    hits = []
    run = subprocess.run

    def capture(args, **kwargs):
        if args[0] in ("ffmpeg", "ffprobe"):
            calls.append(args)
        return run(args, **kwargs)

    def fake_parse(ydl, url, sniff):
        assert ydl.auth_source == "desktop"
        return [
            {
                "id": "example",
                "title": "Authorization: isolated-fixture",
                "duration": 2,
                "formats": [
                    {
                        "format_id": "mp4",
                        "ext": "mp4",
                        "vcodec": "h264",
                        "acodec": "aac",
                        "url": f"http://127.0.0.1:{server.server_port}/video.mp4?token=hidden",
                        "http_headers": {"X-Demo": "mock-header"},
                    }
                ],
            }
        ], False

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((bool(self.headers.get("Cookie")), self.headers.get("X-Demo") == "mock-header"))
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(original.stat().st_size))
            self.end_headers()
            self.wfile.write(original.read_bytes())

        def log_message(self, *args):
            pass

    monkeypatch.setattr(subprocess, "run", capture)
    monkeypatch.setattr(media, "parse", fake_parse)
    destination = tmp_path / "片段🌺"
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            code = main(
                [
                    "fetch",
                    "https://www.bilibili.com/video/BVMOCK",
                    "--section",
                    "0:01-0:02",
                    "--precise",
                    "--out",
                    str(destination),
                    "--subs",
                    "--json",
                ]
            )
        finally:
            server.shutdown()
            worker.join()
    output = capsys.readouterr()
    assert code == 6 and json.loads(output.out)["missing"][0]["role"] == "subtitle"
    assert hits == [(False, True)] and not output.err
    assert any("-ss" in args for args in calls)
    assert all("http" not in str(args) for args in calls)
    text = (destination / "manifest.json").read_text("utf8") + output.out + str(calls)
    for value in ("mock-header", "isolated-fixture", "token=", "Cookie", "hidden"):
        assert value not in text
    assert abs(verify(destination)["assets"][0]["duration"] - 1) < 0.1
    assert file.read_bytes() == secure_store.MAGIC + blob
    video = next(destination.glob("*.mp4"))
    video.write_bytes(video.read_bytes()[:100])
    assert verify(destination)["state"] == "failed"


def test_login_closed_before_save(monkeypatch, tmp_path):
    from app import secure_store
    from link_intake.paths import data_root

    state = {"closed": False}

    class Browser:
        def __init__(self, args, **kwargs):
            profile = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--user-data-dir="))
            assert Path(profile).parent == data_root()
            assert args[-1] == "--app=https://yuanbao.tencent.com/"
            (Path(profile) / "DevToolsActivePort").write_text("12345\n")
            state["profile"] = Path(profile)

        def poll(self):
            return 0 if state["closed"] else None

    class Page:
        def json(self):
            return [
                {
                    "type": "page",
                    "url": auth.YUANBAO,
                    "webSocketDebuggerUrl": "ws://127.0.0.1:12345/devtools/page/mock",
                }
            ]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            state["closed"] = True

        def send(self, message):
            assert json.loads(message)["params"]["urls"] == [auth.YUANBAO]

        def recv(self, **kwargs):
            assert not auth.site_file(data_root(), "tencent.com").exists()
            return json.dumps(
                {
                    "id": 1,
                    "result": {
                        "cookies": [
                            dict(
                                domain=domain,
                                path="/",
                                secure=True,
                                expires=-1,
                                name="hy_token",
                                value="fixture",
                            )
                            for domain in (".tencent.com", "unrelated.example")
                        ]
                    },
                }
            )

    monkeypatch.setattr(auth, "browser_path", lambda: "browser")
    monkeypatch.setattr(auth.subprocess, "Popen", Browser)
    monkeypatch.setattr(auth.time, "sleep", lambda _: None)
    monkeypatch.setattr("requests.Session.get", lambda *_args, **_kwargs: Page())
    monkeypatch.setattr("websockets.sync.client.connect", lambda *_args, **_kwargs: Page())
    if os.name != "nt":
        pytest.skip("Windows DPAPI")
    assert auth.login()["state"] == "saved"
    assert state["closed"] and not state["profile"].exists()
    assert not desktop().exists()
    contents = auth.site_file(data_root(), "tencent.com").read_bytes()
    assert contents.startswith(secure_store.MAGIC) and b"fixture" not in contents
    assert b"unrelated" not in secure_store.dpapi(contents[4:], False)
