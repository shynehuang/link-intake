import argparse
import contextlib
import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path

from .errors import Stop
from .routes import links, route


def utf8():
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(2, "invalid_arguments")


def parser():
    root = Parser(prog="link-intake", allow_abbrev=False)
    root.add_argument("--json", action="store_true", help="write a single UTF-8 JSON object")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor").add_argument("--auth-status", action="store_true")
    commands.add_parser("verify").add_argument("target")
    commands.add_parser("auth").add_argument("site", choices=["yuanbao"])
    for name in ("classify", "inspect", "fetch", "import"):
        command = commands.add_parser(name, allow_abbrev=False)
        if name != "import":
            command.add_argument("text", nargs="?")
            command.add_argument("--stdin", action="store_true")
        if name in ("inspect", "fetch"):
            command.add_argument("--sniff", action="store_true")
            command.add_argument(
                "--auth-mode", choices=["auto", "anonymous", "cli", "desktop"], default="auto"
            )
        if name in ("import", "fetch"):
            target = command.add_mutually_exclusive_group()
            target.add_argument("--out", type=Path)
            target.add_argument("--dest", choices=["inbox", "library"], default="inbox")
        if name == "import":
            command.add_argument("files", nargs="+")
            command.add_argument("--title", default="")
            command.add_argument("--platform", default="manual")
        if name == "fetch":
            command.add_argument("--pick")
            command.add_argument("--fingerprint")
            command.add_argument("--quality", default="best")
            command.add_argument("--section")
            for option in ("batch", "subs", "precise", "cover"):
                command.add_argument("--" + option, action="store_true")
    return root


def doctor(status):
    spec = importlib.util.find_spec("app")
    version = ""
    if spec and spec.origin:
        match = re.search(r"APP_VERSION = ['\"]([\d.]+)", Path(spec.origin).read_text(encoding="utf-8"))
        version = match[1] if match else ""
    result = {
        "python": sys.version.split()[0],
        "upstream": version,
        "baseline_ok": version == "2.9.7",
        "tools": {
            name: bool(shutil.which(name)) for name in ("uv", "ffmpeg", "ffprobe", "deno", "node")
        },
    }
    if status:
        from .auth import auth_status

        result["sites"] = auth_status()
    if not result["baseline_ok"] or not all(
        result["tools"][name] for name in ("uv", "ffmpeg", "ffprobe")
    ):
        raise Stop(1, "runtime_incomplete", **result)
    return result


def dispatch(args):
    if args.command == "doctor":
        return doctor(args.auth_status)
    if args.command == "auth":
        from .auth import login

        return login()
    if args.command in ("import", "verify"):
        from .assets import import_files, verify

        return import_files(args) if args.command == "import" else verify(args.target)
    if args.stdin == (args.text is not None):
        raise Stop(2, "one_input_required")
    urls = links(sys.stdin.read() if args.stdin else args.text)
    routes = [route(url) for url in urls]
    if args.command == "classify":
        return {"items": routes}
    if not args.stdin and any(
        re.search(r"[?&](?:[\w-]*token|eid|auth_key|signature|sign|x-amz-signature|key|pwd)=", url, re.I)
        for url in urls
    ):
        raise Stop(2, "use_stdin")
    if any(item["route"] == "import" for item in routes):
        raise Stop(2, "manual_import_required")
    from .media import fetch, inspect

    if args.command == "inspect":
        return {"results": [inspect(url, args) for url in urls]}
    return fetch(urls, args)


def execute(argv):
    from .paths import data_root

    data_root()
    if "--json" in argv and ("--help" in argv or "-h" in argv):
        return {"help": parser().format_help()}
    return dispatch(parser().parse_args([arg for arg in argv if arg != "--json"]))


def main(argv=None):
    utf8()
    argv = sys.argv[1:] if argv is None else argv
    if "--json" not in argv and any(arg in ("-h", "--help") for arg in argv):
        parser().parse_args(argv)
    try:
        with open(os.devnull, "w", encoding="utf-8") as sink:
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                result = execute(argv)
        state = result.get("state", "ok")
        code = {"partial": 6, "failed": 1}.get(state, 0)
        reason = "verification_incomplete" if code else "ok"
    except Stop as exc:
        code, reason, result = exc.code, exc.reason, exc.details
        state = result.get("state", "failed")
    except (Exception, KeyboardInterrupt):
        code, reason, result, state = 1, "operation_failed", {}, "failed"
    record = dict(result, schema_version=1, ok=code == 0, state=state, exit_code=code, reason=reason)
    try:
        output = json.dumps(
            record, ensure_ascii=False, allow_nan=False, indent=None if "--json" in argv else 2
        )
    except (TypeError, ValueError):
        code = 1
        output = json.dumps(
            dict(schema_version=1, ok=False, state="failed", exit_code=1, reason="invalid_result")
        )
    print(output, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
