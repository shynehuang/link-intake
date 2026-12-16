import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from PIL import Image

from app import core
from link_intake import media
from link_intake.cli import main
from link_intake.errors import Stop
from link_intake.selection import fingerprints


def invoke(capsys, *args):
    code = main([*args, "--json"])
    output = capsys.readouterr()
    result = json.loads(output.out)
    assert result["exit_code"] == code
    assert not output.err
    return result


@pytest.mark.parametrize("status", [401, 403, 429, 503, 200])
def test_hard_stop_real_http(status, capsys):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.command)
            self.send_response(status)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<title>Captcha</title>")

        do_HEAD = do_GET

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/mock"
            result = invoke(capsys, "inspect", url, "--sniff")
            assert result["exit_code"] == (43 if status in (429, 503) else 42)
            assert len(hits) == 1
        finally:
            server.shutdown()
            worker.join()


def test_multiple_then_expand(monkeypatch):
    events = []
    entries = [{"formats": [1]}, {"formats": [2]}, {"_type": "url", "url": "next"}]
    monkeypatch.setattr(core, "extract", lambda *_: {"_type": "playlist", "entries": entries})
    parser = core.Parser(None)
    parser.submit(
        "mock",
        lambda _, item: events.append(item),
        lambda *_: pytest.fail(),
        lambda _, refs: events.extend(refs),
        on_done=lambda: events.append("done"),
    ).result()
    assert events == [*entries, "done"]
    monkeypatch.setattr(core, "extract", lambda *_: (_ for _ in ()).throw(Stop(42, "challenge")))
    with pytest.raises(Stop):
        parser.submit("mock", None, None, on_done=lambda: events.append("stopped")).result()
    assert events[-1] == "stopped"


def gallery():
    return {
        "id": "demo",
        "vd_gallery": [
            {"url": "https://example.org/left.jpg?token=private"},
            {"url": "https://example.org/right.jpg", "live": {"url": "https://example.org/live.mp4"}},
        ],
    }


@pytest.mark.parametrize("value", ["", "[]", "0", "-1", "2,2", "1,", "3"])
def test_empty_pick(monkeypatch, capsys, tmp_path, value):
    monkeypatch.setattr(media, "parse", lambda *_: ([gallery()], False))
    monkeypatch.setattr(
        "link_intake.transport.IntakeDL.file", lambda *_: pytest.fail("unexpected download")
    )
    result = invoke(
        capsys, "fetch", "https://example.org/post", "--pick", value, "--out", str(tmp_path / "out")
    )
    assert result["exit_code"] == 2
    assert not (tmp_path / "out").exists()
    with pytest.raises(Stop, match="invalid_pick"):
        core.gallery_files(gallery(), pick=[])


def test_gallery_binding(monkeypatch, capsys, tmp_path):
    info = gallery()
    monkeypatch.setattr(media, "parse", lambda *_: ([info], False))
    monkeypatch.setattr(
        "link_intake.transport.IntakeDL.file", lambda *_: pytest.fail("unexpected download")
    )
    url = "https://example.org/post"
    inspected = invoke(capsys, "inspect", url)
    fingerprint = inspected["results"][0]["items"][0]["fingerprint"]
    assert "private" not in str(inspected)
    info["vd_gallery"].reverse()
    for _ in range(2):
        result = invoke(
            capsys,
            "fetch",
            url,
            "--pick",
            "1",
            "--fingerprint",
            fingerprint,
            "--out",
            str(tmp_path / "out"),
        )
        assert result["exit_code"] == 2 and result["reason"] == "inspect_again"
        info["vd_gallery"].reverse()
        info["vd_gallery"][0]["url"] = "https://example.org/new"


@pytest.mark.parametrize("gate", [6, 42, 43])
def test_missing_live_and_partial_priority(monkeypatch, tmp_path, capsys, gate):
    info = gallery()
    monkeypatch.setattr(media, "parse", lambda *_: ([info], False))
    hits = []

    def download(self, path, url, headers):
        hits.append(url)
        if url.endswith(".mp4"):
            if gate == 6:
                raise OSError("missing")
            raise Stop(gate, "stopped")
        Image.new("RGB", (9, 7)).save(path)

    monkeypatch.setattr("link_intake.transport.IntakeDL.file", download)
    target = tmp_path / "out"
    result = invoke(
        capsys,
        "fetch",
        "https://example.org/post",
        "--pick",
        "2",
        "--fingerprint",
        fingerprints(info)[0],
        "--out",
        str(target),
        "--cover",
    )
    assert result["exit_code"] == gate and result["state"] == "partial"
    assert len(hits) == 2 and result["assets"][0]["original_index"] == 2
    assert result["missing"][0]["role"] == "live"
    assert invoke(capsys, "verify", str(target))["exit_code"] == 6


def test_local_only_clip(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(media, "local_tool", lambda *args: calls.append(str(args)))
    media.local_media([tmp_path / "file.mp4"], tmp_path / "out.mp4", (1, 2), True, False)
    assert len(calls) == 1 and "file.mp4" in calls[0]
    assert all(value not in calls[0] for value in ["http:", "https:", "Cookie", "headers"])


def test_custom_gate(monkeypatch, capsys):
    calls = []

    def challenge(*_):
        calls.append(1)
        raise ValueError("请先登录 https://example.org/?token=never_echo")

    monkeypatch.setattr(core, "extract", challenge)
    response = invoke(capsys, "fetch", "https://example.org/post https://example.org/next", "--batch")
    assert response["exit_code"] == 42 and calls == [1] and "never_echo" not in str(response)
    assert invoke(capsys, "inspect", "https://weixin.qq.com/sph/mock")["exit_code"] == 10


def test_format_selection():
    fake = SimpleNamespace(_select_formats=lambda *_: [], build_format_selector=str)
    with pytest.raises(Stop, match="quality_unavailable"):
        media.select_format(fake, {"formats": [{"ext": "mp4"}]}, "720p")
