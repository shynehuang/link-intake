"""Rebuild the vendored Python subset from the pinned upstream Git objects."""

import argparse
import subprocess
from pathlib import Path

COMMIT = "55027f1f05deae12796dea7dd0111db15f23f673"
ROOT = Path(__file__).resolve().parents[1]
RANGES = {
    "__init__": None,
    "extractors": None,
    "secure_store": [(8, 9), (11, 11), (14, 14), (28, 47), (119, 159)],
    "login_check": [(7, 7), (10, 10), (18, 49), (71, 111)],
    "config": [(2, 2), (4, 4), (8, 22), (92, 97)],
    "bilibili": [(10, 10), (18, 19)],
    "core": [
        (1, 1),
        (15, 15),
        (636, 655),
        (792, 861),
        (1428, 1547),
        (1717, 1727),
        (1739, 1756),
    ],
}


def export(source, target):
    def read(name):
        return subprocess.check_output(["git", "-C", source, "show", f"{COMMIT}:{name}"])

    target.mkdir(parents=True, exist_ok=False)
    (target / "LICENSE").write_bytes(read("LICENSE"))
    folder = target / "app"
    folder.mkdir()
    for name, spans in RANGES.items():
        data = read(f"app/{name}.py")
        if spans:
            lines = data.splitlines(keepends=True)
            data = b"".join(b"".join(lines[first - 1 : last]) for first, last in spans)
        (folder / f"{name}.py").write_bytes(data)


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
        for path in args.target.glob("app/*.py"):
            if path.read_bytes() != (ROOT / "vendor/link_downloader/app" / path.name).read_bytes():
                raise SystemExit(f"Replay mismatch: {path.name}")
        if (args.target / "LICENSE").read_bytes() != (ROOT / "LICENSE").read_bytes():
            raise SystemExit("License mismatch")
        print("Upstream replay verified")
