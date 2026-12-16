import os
from pathlib import Path

from .errors import Stop


def desktop():
    return Path(os.getenv("APPDATA") or Path.home()) / "VideoDownloader"


def writable(path):
    target = Path(path).resolve()
    if target.is_relative_to(desktop().resolve()):
        raise Stop(2, "protected_directory")
    return target


def data_root():
    base = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "link-intake"
    return writable(os.getenv("LINK_INTAKE_HOME") or base)
