"""Rebuild the vendored Python subset from the pinned upstream Git objects."""

import argparse
import subprocess
from pathlib import Path

COMMIT = "19d30dbc3a587307ce386943c52ef2f2011ba0fd"
ROOT = Path(__file__).resolve().parents[1]
RANGES = {
    "app/__init__.py": None,
    "app/fsutil.py": None,
    "app/song_tags.py": None,
    "app/extractors.py": None,
    "app/secure_store.py": [(8, 9), (11, 11), (16, 16), (30, 48), (118, 158)],
    "app/login_check.py": [(7, 7), (10, 10), (18, 48), (74, 123)],
    "app/config.py": [(4, 4), (6, 6), (85, 99), (169, 174)],
    "app/bilibili.py": [(11, 11), (20, 21)],
    "app/core/__init__.py": [(1, 1), (138, 138), (159, 159), (215, 215), (229, 229), (231, 231)],
    "app/core/session.py": [(1, 1), (48, 83)],
    "app/core/parser.py": [(1, 1), (4, 4), (6, 6), (30, 152)],
    "app/core/gallery.py": [(1, 1), (8, 17), (30, 46)],
    "app/core/extractors_api.py": [(1, 1), (115, 184)],
}


def python_files(root):
    return {p.relative_to(root) for p in root.rglob("*.py") if "__pycache__" not in p.parts}


def export(source, target):
    def read(name):
        return subprocess.check_output(["git", "-C", source, "show", f"{COMMIT}:{name}"])

    target.mkdir(parents=True, exist_ok=False)
    (target / "LICENSE").write_bytes(read("LICENSE"))
    for rel, spans in RANGES.items():
        data = read(rel)
        if spans:
            lines = data.splitlines(keepends=True)
            data = b"".join(b"".join(lines[first - 1 : last]) for first, last in spans)
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    export(args.source, args.target)
    if not args.baseline:
        for patch in sorted((ROOT / "patches").glob("*.patch")):
            subprocess.run(
                ["git", "-c", "core.autocrlf=false", "apply", "--no-index", patch],
                cwd=args.target,
                check=True,
            )
        actual = python_files(args.target / "app")
        vendor_app = ROOT / "vendor/link_downloader/app"
        expected = python_files(vendor_app)
        if actual != expected:
            missing = sorted(str(p) for p in expected - actual)
            extra = sorted(str(p) for p in actual - expected)
            raise SystemExit(f"Replay file mismatch: missing={missing} extra={extra}")
        for rel in sorted(actual):
            if (args.target / "app" / rel).read_bytes() != (vendor_app / rel).read_bytes():
                raise SystemExit(f"Replay mismatch: {rel}")
        if (args.target / "LICENSE").read_bytes() != (ROOT / "LICENSE").read_bytes():
            raise SystemExit("License mismatch")
        print("Upstream replay verified")
