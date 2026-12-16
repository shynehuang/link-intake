import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .errors import Stop
from .paths import data_root, desktop, writable

YUANBAO = "https://yuanbao.tencent.com/"
TENCENT = "tencent.com"


@contextmanager
def site_lock(site):
    if os.name != "nt" or site not in sites():
        yield
        return
    import msvcrt

    folder = writable(data_root() / "locks")
    folder.mkdir(parents=True, exist_ok=True)
    with writable(folder / (site + ".lock")).open("a+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Stop(2, "site_busy") from None
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def sites():
    from app.login_check import SITES

    return sorted(
        {*SITES, "kuaishou.com", "ixigua.com", "acfun.cn", "soundcloud.com", "dailymotion.com"}
    )


def site_file(root, site):
    if site not in sites():
        raise Stop(2, "unknown_site")
    relative = "bilibili.bin" if site == "bilibili.com" else f"cookies/site_{site}.bin"
    path = root / relative
    if path.resolve() != root.resolve() / relative:
        raise Stop(2, "redirected_auth_file")
    return path


def metadata(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return {"present": False, "updated": False}
    except OSError:
        return {"present": None, "updated": None}
    return {"present": path.is_file() and stat.st_size > 4, "updated": stat.st_mtime > 0}


def auth_status():
    result = {}
    for site in sites():
        records = {
            name: metadata(site_file(root, site))
            for name, root in (("cli", data_root()), ("desktop", desktop()))
        }
        found = [record["present"] for record in records.values()]
        state = "saved_unverified" if any(found) else "unknown" if None in found else "missing"
        result[site] = dict(records, state=state)
    return result


def read_record(path, site):
    from app import login_check, secure_store

    try:
        with path.open("rb") as stream:
            if stream.read(4) != secure_store.MAGIC or os.name != "nt":
                raise Stop(10, "auth_invalid")
            data = secure_store.dpapi(stream.read(), False)
        records = secure_store.parse_cookies(data.decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, OverflowError):
        raise Stop(10, "auth_unreadable") from None
    if not records:
        raise Stop(10, "auth_invalid")
    records = login_check.of_site(site, records)
    names = login_check.SITES[site][2] if site in login_check.SITES else ()
    required = [item for item in records if item.value and (not names or item.name in names)]
    if not required:
        raise Stop(10, "auth_missing")
    if all(item.is_expired() for item in required):
        raise Stop(10, "auth_expired")
    return [item for item in records if not item.is_expired()]


def credentials(url, mode="auto"):
    from app.login_check import key_of
    from .routes import uses_yuanbao

    site = key_of(url)
    if site == "gifshow.com":
        site = "kuaishou.com"
    required = uses_yuanbao(url)
    if site in sites() and mode != "anonymous" and (site != TENCENT or required):
        for name, root in (("cli", data_root()), ("desktop", desktop())):
            if mode in ("auto", name):
                records = read_record(site_file(root, site), site)
                if records:
                    return records, name
    if required:
        raise Stop(10, "auth_missing", login="link-intake auth yuanbao", external="yuanbao")
    return [], "anonymous"


def save_yuanbao(records):
    from app import secure_store

    if os.name != "nt":
        raise Stop(1, "dpapi_unavailable")
    destination = writable(site_file(data_root(), TENCENT))
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = secure_store.dump_cookies(records).encode()
    blob = secure_store.MAGIC + secure_store.dpapi(payload, True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        stream.write(blob)
    try:
        os.replace(stream.name, destination)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def browser_path():
    for name, suffix in (("msedge", "Microsoft/Edge"), ("chrome", "Google/Chrome")):
        if binary := shutil.which(name):
            return binary
        for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if key in os.environ:
                path = Path(os.environ[key]) / suffix / "Application" / f"{name}.exe"
                if path.is_file():
                    return str(path)
    raise Stop(1, "browser_unavailable")


def browser_records(sock):
    from app import secure_store

    sock.send(json.dumps({"id": 1, "method": "Network.getCookies", "params": {"urls": [YUANBAO]}}))
    while True:
        response = json.loads(sock.recv(timeout=3))
        if response.get("id") == 1:
            break
    cookies = []
    for item in response.get("result", {}).get("cookies", []):
        if item["domain"].lstrip(".") not in ("yuanbao.tencent.com", TENCENT):
            continue
        expires = max(0, int(item["expires"]))
        line = "\t".join(
            (
                item["domain"],
                str(item["domain"].startswith(".")),
                item["path"],
                str(item["secure"]),
                str(expires),
                item["name"],
                item["value"],
            )
        )
        cookies.extend(secure_store.parse_cookies(line))
    return cookies


def login():
    import requests
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect
    from app.login_check import login_cookies

    root = data_root()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as folder, requests.Session() as local:
        local.trust_env = False
        active = Path(folder) / "DevToolsActivePort"
        process = subprocess.Popen(
            [
                browser_path(),
                f"--user-data-dir={folder}",
                "--remote-debugging-port=0",
                "--disable-background-mode",
                "--no-first-run",
                "--no-default-browser-check",
                f"--app={YUANBAO}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        records = []
        try:
            while process.poll() is None:
                time.sleep(0.5)
                try:
                    port = int(active.read_text().splitlines()[0])
                    pages = local.get(f"http://127.0.0.1:{port}/json/list", timeout=2).json()
                    for page in pages:
                        if page["type"] != "page" or not page["url"].startswith(YUANBAO):
                            continue
                        endpoint = page["webSocketDebuggerUrl"]
                        if not endpoint.startswith(f"ws://127.0.0.1:{port}/devtools/page/"):
                            continue
                        with connect(endpoint, proxy=None, open_timeout=2, close_timeout=1) as sock:
                            records = browser_records(sock)
                except (OSError, ValueError, IndexError, KeyError, WebSocketException):
                    continue
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    if not login_cookies(TENCENT, records):
        raise Stop(10, "auth_missing")
    with site_lock(TENCENT):
        save_yuanbao(records)
    return {"site": TENCENT, "source": "cli", "state": "saved"}
