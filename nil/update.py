"""Nil keeps itself up to date.

Every few hours Nil reads a small signed file (latest.json) from its release page. If there is a newer
Nil, it downloads it, checks the checksum, and swaps it in: Windows lets a running program be renamed,
so the old Nil.exe becomes Nil.old.exe and the new one takes its name. The next start uses the new
version (or the user presses "Restart now"). If there is a newer Nil Boot image, it downloads that too.

latest.json is signed with Nil's release key, so a changed or fake file is ignored even if someone
got hold of the release page. Make releases with release.py.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import platform
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request

SYSTEM = platform.system()
RELEASES = os.environ.get("NIL_RELEASES", "https://github.com/sanjaiy003/nil/releases/latest/download/")
RELEASE_PUBLIC_KEY = "XBovePWTWNGSeq_fvvmn8oFg74_zHVRWD7mt7a_OyVA"
CHECK_EVERY = 6 * 3600

state: dict = {"checking": False, "installed": None, "error": None, "latest": None, "checked_at": None, "notes": ""}


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def newer(a: str, b: str) -> bool:
    """Is version a newer than version b?"""
    def parts(v):
        return tuple(int(x) if x.isdigit() else 0 for x in v.lstrip("v").split("."))
    return parts(a) > parts(b)


def verify_manifest(doc: dict) -> dict:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from .sign import canonical
    body = {k: v for k, v in doc.items() if k != "signature"}
    Ed25519PublicKey.from_public_bytes(_b64d(RELEASE_PUBLIC_KEY)).verify(_b64d(doc.get("signature", "")), canonical(body))
    return body


def _get(url: str, timeout: int = 30) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Nil-updater"}), timeout=timeout) as r:
        return r.read()


def data_dir() -> str:
    from . import paths
    return paths.sub("update")


def _download(url: str, dest: str, sha256: str, progress=None) -> None:
    """Download into a brand-new file Nil creates itself, then check it. Never trusts a file that was already there."""
    from . import paths
    h = hashlib.sha256()
    tmp = dest + ".part"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Nil-updater"}), timeout=60) as r, \
            paths.fresh_file(tmp) as f:
        for chunk in iter(lambda: r.read(1024 * 1024), b""):
            h.update(chunk)
            f.write(chunk)
            if progress:
                progress(len(chunk))
    if h.hexdigest() != sha256.lower():
        os.remove(tmp)
        raise RuntimeError("download damaged (checksum mismatch)")
    if os.path.lexists(dest):
        os.remove(dest)
    os.replace(tmp, dest)


def swap_in(new_exe: str, current: str) -> None:
    """Put new_exe where current is, while current is running."""
    old = os.path.splitext(current)[0] + ".old.exe"
    if os.path.exists(old):
        try:
            os.remove(old)
        except OSError:
            old = os.path.splitext(current)[0] + f".old-{int(time.time())}.exe"
    os.replace(current, old)
    try:
        shutil.copy2(new_exe, current)
    except Exception:
        os.replace(old, current)
        raise


def clean_old(current: str | None = None) -> None:
    current = current or sys.executable
    folder, stem = os.path.dirname(current), os.path.splitext(os.path.basename(current))[0]
    for name in os.listdir(folder or "."):
        if name.startswith(stem + ".old") and name.endswith(".exe"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def fetch_manifest() -> dict | None:
    """The newest signed latest.json, or None when nothing has been published yet."""
    try:
        raw = _get(RELEASES + "latest.json")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            state.update(unpublished=True, checked_at=time.time())
            return None
        raise
    doc = verify_manifest(json.loads(raw))
    state.update(latest=doc.get("version"), notes=doc.get("notes", ""), checked_at=time.time(), unpublished=False,
                 boot=doc.get("boot"), manifest=doc)
    return doc


def check(version: str, busy=lambda: False) -> None:
    """One round: read the signed latest.json; update Nil itself and its helper tools.
    The boot image (1.1 GB) is only fetched when someone needs it: see bootmaker.ensure_image."""
    frozen = getattr(sys, "frozen", False)
    state.update(checking=True, error=None)
    try:
        doc = fetch_manifest()
        if doc is None:
            return
        exe = (doc.get("apps") or {}).get(PLATFORM) or (doc.get("exe") if PLATFORM == "windows" else None)
        if exe and newer(doc["version"], version) and frozen and state["installed"] != doc["version"]:
            os.makedirs(data_dir(), exist_ok=True)
            dest = os.path.join(data_dir(), f"Nil-{doc['version']}{'.exe' if PLATFORM == 'windows' else ''}")
            logging.info("update: downloading Nil %s", doc["version"])
            _download(exe["url"], dest, exe["sha256"])
            install_app(dest)
            state["installed"] = doc["version"]
            logging.info("update: Nil %s installed, used from the next start", doc["version"])
        from . import tools
        tools.apply_manifest(doc.get("tools"))
        from . import bootmaker
        if bootmaker.image_path() and doc.get("boot") and bootmaker.image_is_outdated(doc["boot"]) and not busy():
            # people who already use Nil Boot get the newer one in the background
            bootmaker.ensure_image(doc["boot"])
    except Exception as e:
        logging.info("update: check failed: %s", e)
        state["error"] = str(e)
    finally:
        state["checking"] = False


PLATFORM = {"Windows": "windows", "Darwin": "darwin"}.get(SYSTEM, "linux")


def current_app() -> str:
    """The file (or .app bundle) that is this copy of Nil."""
    exe = sys.executable
    if PLATFORM == "darwin" and ".app/Contents/MacOS/" in exe:
        return exe.split(".app/Contents/MacOS/")[0] + ".app"
    return os.environ.get("APPIMAGE") or exe


def install_app(new: str) -> None:
    cur = current_app()
    if PLATFORM == "windows":
        swap_in(new, cur)
        os.remove(new)
    elif PLATFORM == "darwin":                       # update file is a zipped Nil.app
        import zipfile
        stage = cur + ".new"
        shutil.rmtree(stage, ignore_errors=True)
        with zipfile.ZipFile(new) as z:
            z.extractall(stage)
        inner = os.path.join(stage, "Nil.app")
        old = cur + ".old"
        shutil.rmtree(old, ignore_errors=True)
        os.replace(cur, old)
        os.replace(inner, cur)
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)
        os.remove(new)
    else:                                            # Linux AppImage: replace the file, keep it executable
        os.chmod(new, 0o755)
        os.replace(new, cur)


def _update_boot_image(boot: dict) -> None:
    from . import bootmaker, paths
    want = boot["sha256"].lower()
    side = os.path.join(bootmaker.data_dir(), bootmaker.ISO_NAME + ".sha256")
    try:
        if bootmaker.image_path() and open(side).read().split()[0].lower() == want:
            return
    except (OSError, IndexError):
        pass
    if bootmaker.parts():
        return
    from .wipe import Job
    os.makedirs(bootmaker.data_dir(), exist_ok=True)
    job = Job(device={"id": "boot-image", "name": "Nil Boot image", "demo": False}, method="boot_image")
    job.total = int(boot.get("size") or 1_100_000_000)
    state["boot_job"] = job
    logging.info("update: downloading Nil Boot %s", boot.get("version", ""))
    tmp = os.path.join(bootmaker.data_dir(), "download.iso")
    try:
        def tick(n):
            job.check()
            job.done += n
        job.state, job.phase, job.phase_label = "running", "download", "Downloading the new Nil Boot"
        _download(boot["url"], tmp, want, tick)
        bootmaker.install_image(job, tmp, want)          # checks it's Nil Boot, then puts it in place with its checksum
    except Exception as e:
        job.state, job.grade, job.error = "failed", "FAILED", str(e)
        logging.info("update: Nil Boot download didn't finish: %s", e)
        if os.path.exists(tmp):
            os.remove(tmp)
    finally:
        job.finished = time.time()


def start_background(version: str, busy=lambda: False) -> None:
    if not getattr(sys, "frozen", False):
        return
    try:
        clean_old()
        for f in os.listdir(data_dir()) if os.path.isdir(data_dir()) else []:
            os.remove(os.path.join(data_dir(), f))           # leftovers are never reused
    except Exception:
        pass

    def loop():
        time.sleep(20)
        while True:
            check(version, busy)
            time.sleep(CHECK_EVERY)

    threading.Thread(target=loop, name="nil-update", daemon=True).start()
