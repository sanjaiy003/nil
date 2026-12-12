"""Make a Nil release: writes latest.json (signed) for the files you're about to publish.

    python release.py 0.4.0 dist/Nil.exe dist/nil-boot.iso --key ../nil-release/release-key.pem --notes "What changed"

Then upload Nil.exe, nil-boot.iso, nil-boot.iso.sha256 and latest.json to a new GitHub release of the
releases repository (gh release create v0.4.0 ...). Every Nil already out there picks it up within hours.
Keep release-key.pem private: whoever has it can ship updates to every Nil.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nil.sign import canonical  # noqa: E402
from nil.update import RELEASES  # noqa: E402


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("exe", nargs="?", help="Windows Nil.exe (same as --windows)")
    ap.add_argument("iso", nargs="?")
    ap.add_argument("--iso", dest="iso_flag", help="nil-boot.iso")
    ap.add_argument("--windows")
    ap.add_argument("--mac", help="Nil-mac.zip (a zipped Nil.app)")
    ap.add_argument("--linux", help="Nil-linux-x86_64")
    ap.add_argument("--tools", help="JSON file: {'android-windows': {'url','sha256','version','kind','signer'}, ...}")
    ap.add_argument("--key", required=True)
    ap.add_argument("--notes", default="")
    ap.add_argument("--out", default="dist/latest.json")
    a = ap.parse_args()
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(open(a.key, "rb").read(), None)
    base = RELEASES.replace("/latest/download/", f"/download/v{a.version}/")
    doc = {"version": a.version, "notes": a.notes, "apps": {}}
    win = a.windows or a.exe
    for plat, path in (("windows", win), ("darwin", a.mac), ("linux", a.linux)):
        if path and os.path.exists(path):
            doc["apps"][plat] = {"url": base + os.path.basename(path), "sha256": sha256(path), "size": os.path.getsize(path)}
    if "windows" in doc["apps"]:
        doc["exe"] = doc["apps"]["windows"]          # older Nil (0.4) reads this key
    if a.tools:
        doc["tools"] = json.load(open(a.tools))
    a.iso = a.iso or a.iso_flag
    if a.iso:
        doc["boot"] = {"version": a.version, "url": base + "nil-boot.iso", "sha256": sha256(a.iso),
                       "size": os.path.getsize(a.iso)}
    doc["signature"] = base64.urlsafe_b64encode(key.sign(canonical(doc))).decode().rstrip("=")
    with open(a.out, "w") as f:
        json.dump(doc, f, indent=2)
    print("wrote", a.out)


if __name__ == "__main__":
    main()
