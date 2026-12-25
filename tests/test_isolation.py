import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from link_intake import auth
from link_intake.errors import Stop
from link_intake.paths import data_root, desktop

WEIXIN = "https://weixin.qq.com/sph/mock"


def snapshot(folder):
    return {
        path.relative_to(folder): (
            path.stat().st_mtime_ns,
            path.read_bytes() if path.is_file() else None,
        )
        for path in [folder, *folder.rglob("*")]
    }


def test_import_offline():
    folder = desktop()
    folder.mkdir(parents=True)
    for name in ("config.json", "history.db", "tasks.json", "import_pending", "bilibili.txt"):
        (folder / name).write_bytes(b"untouched")
    before = snapshot(folder)
    code = """
import sys, os
from pathlib import Path
root = Path(os.environ["APPDATA"]) / "VideoDownloader"
def block(event, args):
    if event.startswith("socket.connect") or event.startswith("subprocess.Popen"):
        raise AssertionError(event)
    if event in ("open", "os.listdir", "os.scandir") and str(args[0]).startswith(str(root)):
        raise AssertionError("desktop access")
sys.addaudithook(block)
from link_intake.cli import main
assert main(["classify", "https://youtu.be/AbcdEfGhI12", "--json"]) == 0
assert main(["doctor", "--json"]) == 0
assert not any(key == "app" or key.startswith("app.") for key in sys.modules)
from app import config, bilibili, core
assert Path(config.DATA) == Path(os.environ["LINK_INTAKE_HOME"])
assert config.DATA == bilibili.DATA_DIR
assert not Path(config.DATA).exists()
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, check=True)
    assert "sites" not in json.loads(result.stdout.splitlines()[1])
    assert snapshot(folder) == before


def test_doctor_only_stats(monkeypatch):
    path = auth.site_file(desktop(), "youtube.com")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"VDS1mock")
    monkeypatch.setattr(Path, "open", lambda *_: pytest.fail("metadata only"))
    records = auth.auth_status()
    assert records["youtube.com"]["state"] == "saved_unverified"
    assert records["tencent.com"]["state"] == "missing"


def test_redirected_home(monkeypatch):
    monkeypatch.setenv("LINK_INTAKE_HOME", str(desktop() / "nested"))
    with pytest.raises(Stop, match="protected_directory"):
        data_root()


def encrypted(site, name, expires=0):
    from app.secure_store import MAGIC, dpapi

    payload = f".{site}\tTRUE\t/\tTRUE\t{expires}\t{name}\tfixture\n"
    return MAGIC + dpapi(payload.encode(), True)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_dpapi_site_only(monkeypatch):
    path = auth.site_file(desktop(), "tencent.com")
    path.parent.mkdir(parents=True)
    path.with_suffix(".txt").write_bytes(b"ignored")
    (path.parent / "site_youtube.com.bin").write_bytes(b"invalid")
    original = Path.open

    def checked(self, *args, **kwargs):
        if self.is_relative_to(desktop()):
            assert self == path and args == ("rb",)
        return original(self, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "open", checked)
        with pytest.raises(Stop, match="auth_missing") as error:
            auth.credentials(WEIXIN)
        assert error.value.code == 10
    for blob, reason in [
        (b"VDS0fixture", "auth_invalid"),
        (b"VDS1broken", "auth_unreadable"),
        (encrypted("tencent.com", "hy_token", 1), "auth_expired"),
        (encrypted("other.example", "hy_token"), "auth_missing"),
    ]:
        path.write_bytes(blob)
        before = snapshot(desktop())
        with pytest.raises(Stop, match=reason) as error:
            auth.credentials(WEIXIN)
        assert error.value.code == 10
        assert snapshot(desktop()) == before
    path.write_bytes(encrypted("tencent.com", "hy_token"))
    before = snapshot(desktop())
    with monkeypatch.context() as context:
        context.setattr(Path, "open", checked)
        cookies, source = auth.credentials(WEIXIN)
        assert source == "desktop" and len(cookies) == 1
        auth.save_yuanbao(cookies)
        assert auth.credentials(WEIXIN)[1] == "cli"
        assert auth.credentials(WEIXIN, "desktop")[1] == "desktop"
        assert auth.credentials(WEIXIN, "cli")[1] == "cli"
        from app.core import new_ydl
        from app.extractors import WeixinChannelsIE

        with new_ydl({}, WEIXIN) as ydl:
            assert WeixinChannelsIE(ydl)._get_cookies("https://yuanbao.tencent.com/").get("hy_token")
    assert snapshot(desktop()) == before
    assert auth.site_file(data_root(), "tencent.com").read_bytes().startswith(b"VDS1")
    bili = auth.site_file(desktop(), "bilibili.com")
    bili.write_bytes(encrypted("bilibili.com", "SESSDATA"))
    before = snapshot(desktop())
    assert auth.credentials("https://b23.tv/sample")[1] == "desktop"
    assert snapshot(desktop()) == before


def test_site_whitelist():
    with pytest.raises(Stop, match="unknown_site"):
        auth.site_file(desktop(), "../pan/accounts.dat")
    assert auth.credentials("https://notx.com/example") == ([], "anonymous")


@pytest.mark.skipif(os.name != "nt", reason="Windows locking")
def test_site_lock():
    with auth.site_lock("tencent.com"), auth.site_lock("bilibili.com"):
        with pytest.raises(Stop, match="site_busy"), auth.site_lock("tencent.com"):
            pytest.fail("concurrent access")
    with auth.site_lock("tencent.com"):
        assert not desktop().exists()


def test_nameless_cookie_wire_roundtrip():
    import http.cookiejar
    import urllib.request

    from app import secure_store

    def cookie_header(name, value):
        cookie = http.cookiejar.Cookie(
            0,
            name,
            value,
            None,
            False,
            ".example.invalid",
            True,
            True,
            "/",
            True,
            True,
            None,
            True,
            None,
            None,
            {},
        )
        jar = http.cookiejar.CookieJar()
        jar.set_cookie(cookie)
        request = urllib.request.Request("https://www.example.invalid/")
        jar.add_cookie_header(request)
        return cookie, request.get_header("Cookie")

    standard, standard_header = cookie_header("synthetic-nameless", None)
    assert standard_header == "synthetic-nameless"
    _, leading_eq_header = cookie_header("", "synthetic-nameless")
    assert leading_eq_header == "=synthetic-nameless"

    parsed = secure_store.parse_cookies(secure_store.dump_cookies([standard]))
    assert len(parsed) == 1
    assert parsed[0].name == "synthetic-nameless"
    assert parsed[0].value is None
    jar = http.cookiejar.CookieJar()
    jar.set_cookie(parsed[0])
    request = urllib.request.Request("https://www.example.invalid/")
    jar.add_cookie_header(request)
    assert request.get_header("Cookie") == "synthetic-nameless"
