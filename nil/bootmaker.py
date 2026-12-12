"""Make a Nil boot pen drive from nil-boot.iso, and bring certificates back from one.

The image is written byte for byte over the whole stick, then read back and compared by SHA-256.
On first boot, Nil Boot adds a small NILCERTS partition in the stick's free space; certificates
made while erasing laptops are saved there and can be imported here.
"""
from __future__ import annotations

import glob
import hashlib
import logging
import re
import os
import platform
import shutil
import sys
import time

from .wipe import Job, _open, _set_phase, write_pass, Cancelled

SYSTEM = platform.system()
MIN_STICK = 2 * 10**9


ISO_NAME = "nil-boot.iso"
# Where to download Nil Boot from. Upload nil-boot.iso and nil-boot.iso.sha256 to a GitHub release
# (or any web server) and put the .iso link here; leave empty to hide the Download button.
BOOT_IMAGE_URL = ""          # comes from Nil's signed update file (update.py), never typed in by anyone


def data_dir() -> str:
    """Nil keeps the boot image in its own locked-down data folder (see paths.py)."""
    from . import paths
    return paths.sub("boot")


def image_path() -> str | None:
    p = os.path.join(data_dir(), ISO_NAME)
    return p if os.path.exists(p) else None


def is_nil_boot(path: str) -> bool:
    """An ISO 9660 image whose volume name is NILBOOT (byte 32808 of the primary volume descriptor)."""
    try:
        with open(path, "rb") as f:
            f.seek(32768)
            pvd = f.read(72)
        return pvd[1:6] == b"CD001" and pvd[40:72].strip() == b"NILBOOT"
    except OSError:
        return False


def _sha256(path: str, job=None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
            if job is not None:
                job.check()
                job.done += len(chunk)
    return h.hexdigest()


def _expected_hash() -> str | None:
    p = os.path.join(data_dir(), ISO_NAME + ".sha256")
    try:
        return open(p).read().split()[0].lower()
    except (OSError, IndexError):
        return None


def parts() -> list[str]:
    """nil-boot.iso.part1, .part2, ... waiting to be joined (how large images are delivered)."""
    found = glob.glob(os.path.join(data_dir(), ISO_NAME + ".part*"))
    return sorted(found, key=lambda p: int(re.sub(r"\D", "", p.rsplit(".part", 1)[1]) or 0))


def image_info(demo: bool) -> dict:
    p = image_path()
    if p:
        checked = bool(_expected_hash())
        return {"available": True, "path": p, "size": os.path.getsize(p), "checked": checked, "folder": data_dir()}
    if demo:
        return {"available": True, "path": None, "size": 1_121_792_000, "checked": True, "folder": data_dir()}
    return {"available": False, "size": 0, "parts": len(parts()), "folder": data_dir(), "download": bool(BOOT_IMAGE_URL)}


def install_image(job: Job, tmp: str, want: str | None = None) -> None:
    """Check a freshly assembled/copied/downloaded image, then put it in place with its checksum."""
    if not is_nil_boot(tmp):
        os.remove(tmp)
        raise RuntimeError("That file isn't a Nil Boot image.")
    want = want or _expected_hash()
    _set_phase(job, "verify", "Checking the image", os.path.getsize(tmp))
    got = _sha256(tmp, job)
    if want and got != want:
        os.remove(tmp)
        raise RuntimeError("The image is damaged (its checksum doesn't match). Get it again.")
    final = os.path.join(data_dir(), ISO_NAME)
    os.replace(tmp, final)
    from . import paths
    with paths.fresh_file(final + ".sha256") as f:
        f.write(f"{got}  {ISO_NAME}\n".encode())
    for old in (final + ".checked",):
        if os.path.exists(old):
            os.remove(old)
    job.verify_summary = f"Nil Boot image ready ({os.path.getsize(final) / 1e9:.1f} GB), checksum {got[:12]}…"
    job.grade, job.state = "READY", "done"


_finish_image = install_image


def _image_job(job: Job, fill) -> None:
    os.makedirs(data_dir(), exist_ok=True)
    tmp = os.path.join(data_dir(), ISO_NAME + ".tmp")
    try:
        fill(tmp)
        install_image(job, tmp)
    except Cancelled:
        job.state, job.grade, job.error = "cancelled", "FAILED", "Stopped."
    except Exception as e:
        job.state, job.grade, job.error = "failed", "FAILED", str(e)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        job.finished = time.time()


def _copy_into(job: Job, sources: list[str], tmp: str, label: str) -> None:
    _set_phase(job, "copy", label, sum(os.path.getsize(p) for p in sources))
    t0 = time.time()
    from . import paths
    with paths.fresh_file(tmp) as out:
        for src in sources:
            with open(src, "rb") as f:
                for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
                    job.check()
                    out.write(chunk)
                    job.done += len(chunk)
                    job.speed = job.done / max(time.time() - t0, 0.01)


def run_assemble(job: Job) -> None:
    pieces = parts()

    def fill(tmp):
        _copy_into(job, pieces, tmp, "Putting the Nil Boot image together")

    _image_job(job, fill)
    if job.state == "done":
        for p in pieces:
            try:
                os.remove(p)
            except OSError:
                pass


def run_import(job: Job, path: str) -> None:
    def fill(tmp):
        if not is_nil_boot(path):
            raise RuntimeError("That file isn't a Nil Boot image (nil-boot.iso).")
        _copy_into(job, [path], tmp, "Copying the Nil Boot image into Nil")
        side = path + ".sha256"
        if os.path.exists(side):
            shutil.copy2(side, os.path.join(data_dir(), ISO_NAME + ".sha256"))

    _image_job(job, fill)


def image_is_outdated(boot: dict) -> bool:
    return (_expected_hash() or "") != boot.get("sha256", "").lower()


_ensure = {"job": None}


def ensure_image(boot: dict | None = None) -> Job | None:
    """Make sure the newest Nil Boot image is here: download it (checked against the checksum in Nil's
    signed update file) when it's missing or a newer one was published. Returns the running job, if any."""
    from . import update
    j = _ensure["job"]
    if j is not None and j.state == "running":
        return j
    if boot is None:
        doc = update.state.get("manifest") or update.fetch_manifest()
        boot = (doc or {}).get("boot")
    if not boot or (image_path() and not image_is_outdated(boot)):
        return None
    job = Job(device={"id": "boot-image", "name": "Nil Boot image", "demo": False, "model": "", "serial": "", "size": 0},
              method="boot_image")
    _ensure["job"] = job

    def run():
        tmp = os.path.join(data_dir(), "download.iso")
        try:
            os.makedirs(data_dir(), exist_ok=True)
            job.state = "running"
            _set_phase(job, "download", "Downloading Nil Boot" if not image_path() else "Downloading the newer Nil Boot",
                       int(boot.get("size") or 1_100_000_000))
            t0 = time.time()

            def tick(n):
                job.check()
                job.done += n
                job.speed = job.done / max(time.time() - t0, 0.01)
            update._download(boot["url"], tmp, boot["sha256"], tick)
            install_image(job, tmp, boot["sha256"].lower())
            logging.info("Nil Boot %s ready", boot.get("version", ""))
        except Cancelled:
            job.state, job.grade, job.error = "cancelled", "FAILED", "Stopped."
        except Exception as e:
            logging.warning("Nil Boot download failed: %s", e)
            job.state, job.grade = "failed", "FAILED"
            job.error = ("Couldn't download Nil Boot. Check the internet connection; Nil tries again when you come back "
                         "to this tab.")
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            job.finished = time.time()

    import threading
    threading.Thread(target=run, daemon=True).start()
    return job


def run_download(job: Job, url: str = "", fetch_hash: bool = True) -> None:
    url = url or BOOT_IMAGE_URL

    def fill(tmp):
        import urllib.request
        if fetch_hash:
          try:
            with urllib.request.urlopen(url + ".sha256", timeout=30) as r:
                with open(os.path.join(data_dir(), ISO_NAME + ".sha256"), "wb") as f:
                    f.write(r.read())
          except Exception:
            pass
        from . import paths
        with urllib.request.urlopen(url, timeout=60) as r, paths.fresh_file(tmp) as out:
            _set_phase(job, "download", "Downloading Nil Boot", int(r.headers.get("Content-Length") or 0) or 1_100_000_000)
            t0 = time.time()
            for chunk in iter(lambda: r.read(1024 * 1024), b""):
                job.check()
                out.write(chunk)
                job.done += len(chunk)
                job.speed = job.done / max(time.time() - t0, 0.01)

    _image_job(job, fill)


def suitable(device: dict, demo: bool) -> str:
    """'' if the device can become a boot stick, else the reason it can't."""
    if device.get("protected"):
        return device["protected"]
    if not device.get("removable"):
        return "Only pen drives and memory cards can be made into a boot drive"
    size = device.get("display_size") or device.get("size") or 0
    if size < MIN_STICK:
        return "Needs a pen drive of at least 2 GB"
    return ""


HEAD = 1024 * 1024    # the part of the image holding the partition tables


def _write_range(job: Job, fd: int, src, start: int, end: int, t0: float) -> None:
    from . import wipe
    pos = start
    while pos < end:
        job.check()
        n = min(wipe.BLOCK, end - pos)
        src.seek(pos)
        buf = src.read(n)
        buf += bytes(n - len(buf))
        os.lseek(fd, pos, os.SEEK_SET)
        try:
            written = os.write(fd, buf)
        except OSError as e:
            raise RuntimeError(f"Windows stopped Nil writing to the pen drive at {pos / 1e9:,.2f} GB ({e.strerror or e}). "
                               "Unplug it, plug it back in and try again.") from e
        if written != n:
            raise RuntimeError(f"The pen drive stopped accepting data at {pos / 1e9:,.2f} GB.")
        pos += n
        wipe._pump(job, n, t0)
        if job.device["demo"]:
            time.sleep(wipe.DEMO_DELAY)


def _compare_range(job: Job, fd: int, src, start: int, end: int) -> None:
    from . import wipe
    pos = start
    while pos < end:
        job.check()
        n = min(wipe.CHUNK, end - pos)
        aligned = n + (-n % wipe.ALIGN)
        os.lseek(fd, pos, os.SEEK_SET)
        got = os.read(fd, aligned)[:n]
        src.seek(pos)
        want = src.read(n)
        want += bytes(n - len(want))
        if got != want:
            raise RuntimeError(f"The copy on the pen drive doesn't match at {pos / 1e9:,.2f} GB. Try another pen drive.")
        pos += n
        job.done += n


def run_make(job: Job, image: str | None):
    """Write the image to the stick and verify it.

    The first megabyte (the partition tables) is written last. While it's still blank Windows sees an
    empty pen drive and leaves it alone; once the tables appear Windows mounts the new partitions and
    blocks any further raw writes, which is what stopped earlier versions at about 2%."""
    import io
    from . import wipe
    d = job.device
    try:
        _set_phase(job, "prepare", "Getting the pen drive ready", 1, cancellable=False)
        wipe._prepare(job)
        if d["demo"] or not image:
            size = min(d["size"], 32 * 1024 * 1024)
            src = io.BytesIO((b"NILBOOT-DEMO-IMAGE" * (size // 18 + 1))[:size])
        else:
            want = _expected_hash()
            if not want:
                raise RuntimeError("Nil has no checksum for its boot image. Add the image again on the Laptop tab.")
            _set_phase(job, "check_image", "Checking the Nil Boot image first", os.path.getsize(image))
            if _sha256(image, job) != want:
                raise RuntimeError("Nil's copy of the boot image has been changed or damaged. Add it again on the Laptop tab.")
            size = os.path.getsize(image)
            src = open(image, "rb")
        padded = size + (-size % wipe.ALIGN)
        head = min(HEAD, padded)
        try:
            fd = _open(d["path"], True)
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                os.write(fd, bytes(head))                   # blank tables first, so nothing gets mounted
                _set_phase(job, "write_image", "Writing Nil Boot to the pen drive", padded)
                t0 = time.time()
                _write_range(job, fd, src, head, padded, t0)
                os.fsync(fd)
                wipe._drop_cache(fd)
                _set_phase(job, "verify", "Checking the copy", padded)
                job.cancellable = True
                _compare_range(job, fd, src, head, padded)
                _set_phase(job, "finish", "Finishing the pen drive", head, cancellable=False)
                t0 = time.time()
                _write_range(job, fd, src, 0, head, t0)
                os.fsync(fd)
                wipe._drop_cache(fd)
                job.done = 0
                _compare_range(job, fd, src, 0, head)
            finally:
                os.close(fd)
        finally:
            src.close()
        job.verify_summary = "The pen drive was read back and matches the Nil Boot image exactly."
        job.grade, job.state = "READY", "done"
    except Cancelled:
        job.state, job.grade, job.error = "cancelled", "FAILED", "Stopped. The pen drive won't boot until you make it again."
    except Exception as e:
        logging.exception("make boot drive failed")
        job.state, job.grade, job.error = "failed", "FAILED", str(e)
    finally:
        try:
            wipe._finish_platform(job)
        finally:
            job.finished = time.time()


def find_cert_folders(demo: bool) -> list[str]:
    if demo:
        return []
    roots = []
    if SYSTEM == "Windows":
        from .winprep import ps
        r = ps("Get-Volume | Where-Object FileSystemLabel -eq 'NILCERTS' | ForEach-Object { $_.DriveLetter }")
        roots = [f"{l.strip()}:\\" for l in (r.stdout or "").split() if l.strip()]
    else:
        roots = glob.glob("/media/*/NILCERTS") + glob.glob("/run/media/*/NILCERTS")
    return [os.path.join(r, "certificates") for r in roots if os.path.isdir(os.path.join(r, "certificates"))]


def import_certificates(dest: str, demo: bool) -> dict:
    """Bring certificates from a Nil Boot pen drive into this PC's certificates folder.

    Each one must carry a valid signature; it is then countersigned with this PC's own key (Nil Boot's
    key only existed during that session). Anything else on the stick is ignored."""
    if demo:
        return {"imported": 2, "rejected": 0, "demo": True}
    from . import certificate, paths, sign
    os.makedirs(dest, exist_ok=True)
    n = bad = 0
    for folder in find_cert_folders(False):
        for f in glob.glob(os.path.join(folder, "*.html")):
            try:
                if os.path.getsize(f) > 2_000_000:
                    raise ValueError("too big")
                bundle = certificate.extract(open(f, encoding="utf-8").read())
                if not bundle or not bundle.get("signature") or not sign.verify(bundle):
                    raise ValueError("bad signature")
            except Exception as e:
                logging.warning("import: skipped %s: %s", os.path.basename(f), e)
                bad += 1
                continue
            rec = bundle["record"]
            target = os.path.join(dest, certificate._name_for(rec, str(rec.get("certificate_id", "x"))))
            if os.path.exists(target):
                continue
            out = certificate.countersign(bundle)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(certificate.render_bundle(out))
            n += 1
    paths.give_to_user(dest)
    return {"imported": n, "rejected": bad}
