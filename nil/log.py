"""A log file for support: what was wiped, how, and any errors. Never logs file contents."""
from __future__ import annotations

import logging
import logging.handlers
import os
import platform
import tempfile


def folder(boot: bool) -> str:
    if boot:
        return "/media/nil-certs/logs" if os.path.isdir("/media/nil-certs") else "/var/log/nil"
    from . import paths
    return paths.sub("logs")


def setup(boot: bool = False) -> None:
    root = logging.getLogger()
    if any(getattr(h, "_nil", False) for h in root.handlers):
        return
    try:
        os.makedirs(folder(boot), exist_ok=True)
        h = logging.handlers.RotatingFileHandler(os.path.join(folder(boot), "nil.log"), maxBytes=2_000_000,
                                                 backupCount=3, encoding="utf-8")
    except OSError:
        return
    h._nil = True
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root.addHandler(h)
    root.setLevel(logging.INFO)
