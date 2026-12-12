"""Erasing without erasing everything.

free space   Deleted files stay on a drive until something writes over them. Nil fills every free byte
             of a partition with zeros, then removes its filler, so the files you deleted earlier
             can't be brought back. Your current files are not touched.
shred        Overwrites chosen files (or every file in a folder) with zeros, then removes them.

Honest limits, shown in the app and on the result: on SSDs, pen drives and memory cards the drive's
controller may keep old copies in hidden spare flash, and very small files can live inside the file
system's own index. For a whole drive, a full erase is the only complete answer.
"""
from __future__ import annotations

import logging
import os
import platform
import secrets
import shutil
import time

from .wipe import Cancelled, Job

SYSTEM = platform.system()
FILL_PIECE = 1 << 30            # 1 GB files: FAT32 can't hold anything bigger than 4 GB
BLOCK = 8 << 20
ZEROS = bytes(BLOCK)


def _set(job: Job, phase: str, label: str, total: int) -> None:
    job.phase, job.phase_label, job.total, job.done = phase, label, max(int(total), 1), 0
    job._t0 = time.time()


def _tick(job: Job, n: int) -> None:
    job.check()
    job.done += n
    job.speed = job.done / max(time.time() - job._t0, 0.01)


def system_mounts() -> set[str]:
    """Where the operating system lives. Free-space clearing is allowed there; shredding inside it isn't."""
    if SYSTEM == "Windows":
        return {os.path.splitdrive(os.environ.get("SystemRoot", "C:\\"))[0].upper() + "\\"}
    return {"/"}


def run_free_space(job: Job, mount: str, reserve: int = 0) -> None:
    """Fill the free space of the partition at `mount`, then delete the filler."""
    folder = os.path.join(mount, f".nil-free-space-{secrets.token_hex(3)}")
    try:
        free = shutil.disk_usage(mount).free
        if mount.upper() in system_mounts() or mount in system_mounts():
            reserve = max(reserve, 512 << 20)     # leave Windows / the system a little room while Nil works
        target = max(free - reserve, 0)
        _set(job, "fill", "Writing over the free space", target)
        os.makedirs(folder)
        n = 0
        while job.done < target:
            path = os.path.join(folder, f"fill-{n:05d}.nil")
            n += 1
            try:
                with open(path, "wb", buffering=0) as f:
                    written = 0
                    while written < FILL_PIECE and job.done < target:
                        chunk = min(BLOCK, target - job.done, FILL_PIECE - written)
                        f.write(ZEROS[:chunk])
                        written += chunk
                        _tick(job, chunk)
                    os.fsync(f.fileno())
            except OSError as e:
                if e.errno in (28, 27) or getattr(e, "winerror", 0) in (112, 39):    # disk full: done
                    break
                raise
            if job.device.get("demo"):
                time.sleep(0.05)
        job.done = job.total
        job.grade = "BEST_EFFORT" if job.device.get("kind") in ("ssd", "nvme", "usb", "sd") else "VERIFIED"
        job.verify_summary = (f"{job.total / 1e9:,.1f} GB of free space was overwritten with zeros. "
                              "Files that were on the drive before are untouched.")
        job.notes.append("Clearing free space removes what deleted files left behind. On SSDs, pen drives and "
                         "cards, the drive itself may keep old copies in hidden spare flash.")
        job.state = "done"
    except Cancelled:
        job.state, job.grade, job.error = "cancelled", "FAILED", "Stopped. Part of the free space was overwritten."
    except Exception as e:
        logging.exception("free space failed")
        job.state, job.grade, job.error = "failed", "FAILED", str(e)
    finally:
        job.phase_label = "Removing Nil's filler files"
        shutil.rmtree(folder, ignore_errors=True)
        job.finished = time.time()


# --------------------------------------------------------------------------- shredding files
def _blocked(path: str) -> str | None:
    """Folders Nil won't shred inside: the system, installed programs, Nil itself."""
    p = os.path.realpath(path)
    norm = os.path.normcase(p)
    if SYSTEM == "Windows":
        bad = [os.environ.get(v, "") for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")]
    elif SYSTEM == "Darwin":
        bad = ["/System", "/Library", "/Applications", "/usr", "/bin", "/sbin", "/opt", "/private/etc", "/private/var/db", "/private/var/root"]
    else:
        bad = ["/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/boot", "/var", "/opt", "/snap", "/proc", "/sys", "/dev"]
    for b in filter(None, bad):
        b = os.path.normcase(os.path.realpath(b))
        if norm == b or norm.startswith(b.rstrip("\\/") + os.sep):
            return "Nil doesn't shred system or program folders."
    drive_root = os.path.splitdrive(p)[0] + os.sep if SYSTEM == "Windows" else "/"
    if os.path.normcase(p.rstrip("\\/") + os.sep) == os.path.normcase(drive_root) or p == "/":
        return "Choose files or a folder, not a whole drive. To erase a whole drive, use the Drives tab."
    home = os.path.normcase(os.path.realpath(os.path.expanduser("~")))
    if norm == home:
        return "Nil won't shred your whole home folder. Pick the folders inside it you want gone."
    return None


def plan_shred(paths: list[str]) -> dict:
    """What would be shredded: file count, bytes, and anything refused."""
    files, total, refused = [], 0, []
    for p in paths:
        why = _blocked(p)
        if why:
            refused.append({"path": p, "why": why})
            continue
        if os.path.isdir(p) and not os.path.islink(p):
            for base, dirs, names in os.walk(p):
                for n in names:
                    f = os.path.join(base, n)
                    if not os.path.islink(f) and os.path.isfile(f):
                        files.append(f)
                        total += os.path.getsize(f)
        elif os.path.isfile(p):
            files.append(p)
            total += os.path.getsize(p)
    return {"files": files, "bytes": total, "refused": refused}


def run_shred(job: Job, paths: list[str]) -> None:
    plan = plan_shred(paths)
    failed = []
    try:
        _set(job, "shred", "Overwriting and removing files", plan["bytes"] or 1)
        for f in plan["files"]:
            try:
                size = os.path.getsize(f)
                os.chmod(f, 0o600) if SYSTEM != "Windows" else None
                if SYSTEM == "Windows":
                    import stat
                    os.chmod(f, stat.S_IWRITE)
                with open(f, "r+b", buffering=0) as h:
                    left = size
                    while left > 0:
                        n = min(BLOCK, left)
                        h.write(ZEROS[:n])
                        left -= n
                        _tick(job, n)
                    os.fsync(h.fileno())
                    h.truncate(0)
                ghost = os.path.join(os.path.dirname(f), secrets.token_hex(8))   # don't leave the name behind either
                os.replace(f, ghost)
                os.remove(ghost)
            except Cancelled:
                raise
            except Exception as e:
                failed.append(f"{f}: {e}")
        for p in paths:                         # remove the emptied folders, deepest first
            if os.path.isdir(p) and not _blocked(p):
                for base, dirs, _ in sorted(os.walk(p), key=lambda x: -len(x[0])):
                    try:
                        os.rmdir(base)
                    except OSError:
                        pass
        job.done = job.total
        n = len(plan["files"]) - len(failed)
        job.verify_summary = f"{n:,} file{'s' if n != 1 else ''} ({job.total / 1e6:,.1f} MB) overwritten with zeros and removed."
        if failed:
            job.notes.append(f"{len(failed)} file(s) couldn't be shredded (open in another program, or no permission).")
            job.notes.extend(failed[:20])
        job.notes.append("On SSDs, pen drives and cards the drive may keep old copies of a file in hidden spare flash. "
                         "Copies in backups, cloud sync folders or the Recycle Bin are separate files.")
        job.grade = "FAILED" if failed and n == 0 else "BEST_EFFORT"
        job.state = "done"
    except Cancelled:
        job.state, job.grade, job.error = "cancelled", "FAILED", "Stopped. Some files were already shredded."
    except Exception as e:
        logging.exception("shred failed")
        job.state, job.grade, job.error = "failed", "FAILED", str(e)
    finally:
        job.finished = time.time()
