"""Check a drive without changing it: is it really empty?

For someone who bought a used drive, phone card or laptop, or who wants to see what an erase left.
Nil reads the drive (every byte, or a quick sample) and looks for the start of common files at the
places files begin: photos, videos, documents, archives, databases (WhatsApp and browsers keep
SQLite databases). It never writes anything.

What it can and can't tell you: on a hard disk, blank really means blank. On SSDs, pen drives and
cards, blank means "nothing the drive will give back"; the hidden spare flash can't be read by any
software, so the check can't see it.
"""
from __future__ import annotations

import os
import re
import time

from .wipe import ALIGN, Cancelled, Job, _drop_cache, _open

READ = 16 << 20
SECTOR = 512

# magic bytes at the start of files. MP4/MOV start with a size, so their marker is 4 bytes in.
SIGNATURES = [
    ("photos", rb"\xFF\xD8\xFF[\xDB\xE0\xE1\xE2\xEE]", 0),
    ("photos", rb"\x89PNG\r\n\x1A\n", 0),
    ("photos", rb"\x00\x00\x00.ftypheic", 0),
    ("videos", rb"....ftyp(?:isom|iso2|mp41|mp42|M4V |qt  |3gp4|3gp5|avc1|MSNV)", 0),
    ("documents", rb"%PDF-1\.", 0),
    ("documents", rb"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1", 0),
    ("documents and archives", rb"PK\x03\x04[\x0A\x14]\x00", 0),
    ("archives", rb"Rar!\x1A\x07", 0),
    ("archives", rb"7z\xBC\xAF\x27\x1C", 0),
    ("databases", rb"SQLite format 3\x00", 0),
    ("music", rb"ID3[\x02-\x04]\x00", 0),
]
PATTERN = re.compile(b"|".join(b"(" + s + b")" for _, s, _ in SIGNATURES), re.S)
KIND_OF_GROUP = [k for k, _, _ in SIGNATURES]


def scan_bytes(data: bytes, base: int, found: dict) -> None:
    """Count file starts in data (which begins at disk offset base). Files begin on sector boundaries."""
    for m in PATTERN.finditer(data):
        if (base + m.start()) % SECTOR:
            continue
        kind = KIND_OF_GROUP[m.lastindex - 1]
        found[kind] = found.get(kind, 0) + 1


def _blank(piece: bytes) -> bool:
    return piece.count(0) == len(piece) or piece.count(255) == len(piece)


def run_check(job: Job, mode: str = "quick") -> None:
    d = job.device
    size = d.get("size") or 0
    found: dict[str, int] = {}
    blank = used = 0
    fd = None
    try:
        fd = _open(d["path"], False)
        _drop_cache(fd)
        t0 = time.time()
        if mode == "full":
            job.phase, job.phase_label, job.total, job.done = "check", "Reading every part of the drive", size, 0
            spots = range(0, size, READ)
            piece = READ
        else:
            n = 2000 if size > 2000 * (1 << 20) else max(1, size // (1 << 20))
            piece = 1 << 20
            spots = [(i * max(0, size - piece) // max(1, n - 1)) // ALIGN * ALIGN for i in range(n)]
            job.phase, job.phase_label, job.total, job.done = "check", "Looking at 2,000 spots across the drive", len(spots) * piece, 0
        for off in spots:
            job.check()
            os.lseek(fd, off, os.SEEK_SET)
            want = min(piece, size - off)
            data = os.read(fd, want + (-want % ALIGN))[:want]
            if not data:
                break
            for i in range(0, len(data), 1 << 20):
                part = data[i:i + (1 << 20)]
                if _blank(part):
                    blank += len(part)
                else:
                    used += len(part)
            if not _blank(data):
                scan_bytes(data, off, found)
            job.done += len(data)
            job.speed = job.done / max(time.time() - t0, 0.01)
            if d.get("demo"):
                time.sleep(0.0005 if mode == "quick" else 0.02)
        looked = blank + used
        share = used / looked if looked else 0
        traces = sum(found.values())
        if traces == 0 and share < 0.001:
            verdict, grade = "Looks empty. Nil found no data and no traces of files.", "VERIFIED"
        elif traces == 0:
            verdict, grade = (f"No traces of common files, but {share:.0%} of what Nil read isn't blank "
                              "(it could be a file system, or data Nil doesn't recognise).", "BEST_EFFORT")
        else:
            verdict, grade = "Not empty. Someone could recover files from this drive.", "FAILED"
        job.result = {"mode": mode, "read": looked, "used_share": share, "found": found, "verdict": verdict,
                      "kind": d.get("kind")}
        job.verify_summary = verdict
        job.grade, job.state = grade, "done"
    except Cancelled:
        job.state, job.grade, job.error = "cancelled", "FAILED", "Stopped."
    except Exception as e:
        job.state, job.grade, job.error = "failed", "FAILED", str(e)
    finally:
        if fd is not None:
            os.close(fd)
        job.finished = time.time()
