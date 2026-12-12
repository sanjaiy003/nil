"""The wipe engine: picks the strongest method a device supports, runs it, verifies the result,
and grades it honestly.

Grades
  VERIFIED     every addressable area was erased and the result was checked
  BEST_EFFORT  every sector software can reach was erased and checked, but the drive keeps areas
               software can't reach (flash spare blocks, moved sectors)
  FAILED       something went wrong; the device must not be treated as clean

Standards wording follows NIST SP 800-88 Rev. 2 (September 2025): an overwrite is "Clear", a firmware sanitize or secure
erase is "Purge".

Contexts
  windows   desktop app. NVMe sanitize works; SATA Secure Erase is blocked by Windows.
  linux     Nil Boot (or a Linux machine). Full NVMe sanitize/format, ATA Secure Erase, HPA opening.
"""
from __future__ import annotations

import hashlib
import os
import platform
import random
import threading
import time
import uuid
from dataclasses import dataclass, field

CHUNK = 4 * 1024 * 1024
ALIGN = 4096                 # read/write alignment that works on 512-byte and 4K-sector drives
DEMO_DELAY = float(os.environ.get("NIL_DEMO_DELAY", "0.3"))
SAMPLE = 4096
SYSTEM = platform.system()
CONTEXT = {"Windows": "windows", "Darwin": "mac"}.get(SYSTEM, "linux")

VERIFIED, BEST_EFFORT, FAILED = "VERIFIED", "BEST_EFFORT", "FAILED"
FIRMWARE = ("sanitize_crypto", "sanitize_block", "nvme_format_crypto", "nvme_format_erase", "ata_erase_enhanced", "ata_erase")

# --------------------------------------------------------------------------- method catalog

METHODS = {
    "overwrite": {"title": "Overwrite with zeros", "standard": "NIST SP 800-88 Rev. 2 Clear",
                  "detail": "Replaces everything on the drive with zeros, then checks the result."},
    "overwrite_random": {"title": "Random pass, then zeros", "standard": "NIST SP 800-88 Rev. 2 Clear",
                         "detail": "Writes everything twice (random data, then zeros), so it takes twice as long. "
                                   "Not needed: NIST's 2025 guidance says one pass is enough for modern drives. "
                                   "Only use it if a policy you must follow asks for it. Smart erase doesn't apply."},
    "sanitize_crypto": {"title": "Firmware Crypto Sanitize", "standard": "NIST SP 800-88 Rev. 2 Purge",
                        "detail": "The drive destroys its internal encryption key — every cell, including hidden spare area."},
    "sanitize_block": {"title": "Firmware Block Sanitize", "standard": "NIST SP 800-88 Rev. 2 Purge",
                       "detail": "The drive's controller physically erases every flash block, including spare area."},
    "nvme_format_crypto": {"title": "Firmware Crypto Format", "standard": "NIST SP 800-88 Rev. 2 Purge",
                           "detail": "For drives without Sanitize: the drive replaces its encryption key, making all data unreadable."},
    "nvme_format_erase": {"title": "Firmware Format with Erase", "standard": "NIST SP 800-88 Rev. 2 Purge",
                          "detail": "For drives without Sanitize or crypto erase: the drive erases all user data itself."},
    "ata_erase_enhanced": {"title": "Enhanced Secure Erase", "standard": "NIST SP 800-88 Rev. 2 Purge",
                           "detail": "The drive's own erase command, including spare and moved sectors."},
    "ata_erase": {"title": "Secure Erase", "standard": "NIST SP 800-88 Rev. 2 Purge",
                  "detail": "The drive's own erase command for every user sector."},
}

WHY = {
    "hdd": "Every sector Windows can address is overwritten and read back. Two things are out of reach from "
           "Windows: sectors the drive has moved to spares (shown in the health check) and a hidden area some "
           "computer makers reserve at the end of the disk. Nil Boot opens that hidden area and erases it too.",
    "hdd_linux": "Every sector is overwritten and read back. Nil Boot also opens any hidden area at the end of the "
                 "disk first. Only sectors the drive itself has moved to spares are out of reach.",
    "nvme": "Only the drive's own firmware can reach the spare flash. Sanitize erases all of it.",
    "ssd": "The operating system blocks SATA Secure Erase. Overwrite clears every visible sector; hidden spare flash may keep "
           "fragments. For a Verified wipe, erase it with the Nil boot pen drive.",
    "mac_flash": "macOS can't send a drive its own erase command, so Nil overwrites every visible sector. Hidden spare flash "
                 "may keep fragments. For a Verified erase, use the Nil boot pen drive on a PC.",
    "ssd_linux": "Nil Boot uses the drive's own Secure Erase, which also clears hidden spare flash.",
    "ssd_linux_none": "This drive doesn't offer Secure Erase. Overwrite clears every visible sector; hidden spare "
                      "flash may keep fragments.",
    "usb": "Pen drives have no erase command. Overwrite clears every visible sector; the controller's spare area "
           "can't be reached by any software.",
    "sd": "Memory cards have no erase command software can use. Overwrite clears every visible sector.",
    "flash_fallback": "The drive refused its firmware erase, so Nil overwrote every visible sector instead. "
                      "Hidden spare flash may keep fragments.",
    "unconfirmed_hdd": "You chose “Hard drive”, but Nil couldn't confirm that from the drive itself. The overwrite is "
                       "checked in full, but Nil can't promise there's no hidden flash area.",
    "usb_bridge": "Firmware erase commands aren't sent through USB adapters (it can damage drives). "
                  "Overwrite clears every visible sector. Fit the drive inside a computer and use Nil Boot for a Verified wipe.",
}


def _internal(device: dict) -> bool:
    return device.get("bus") not in ("USB", "SD", "MMC")


def plan_for(device: dict, context: str = CONTEXT, caps: dict | None = None, health: dict | None = None) -> dict:
    kind = device["kind"]
    caps = caps or {}
    grade, why = VERIFIED, WHY["hdd"]
    if kind == "hdd":
        methods = ["overwrite", "overwrite_random"]
        why = WHY["hdd_linux"] if context == "linux" else WHY["hdd"]
        if context == "linux" and _internal(device) and caps.get("secure_erase"):
            methods.append("ata_erase_enhanced" if caps.get("enhanced") else "ata_erase")
        if device.get("chosen_by_user") and device.get("detected_kind") != "hdd":
            grade, why = BEST_EFFORT, WHY["unconfirmed_hdd"]
        if health and health.get("reallocated"):
            grade, why = BEST_EFFORT, health["warnings"][0] if health.get("warnings") else why
    elif kind == "nvme":
        if not _internal(device):
            methods, grade, why = ["overwrite", "overwrite_random"], BEST_EFFORT, WHY["usb_bridge"]
        elif context == "mac":
            methods, grade, why = ["overwrite", "overwrite_random"], BEST_EFFORT, WHY["mac_flash"]
        elif context == "linux" and caps:
            methods = [m for m, ok in (("sanitize_crypto", caps.get("sanitize_crypto")),
                                       ("sanitize_block", caps.get("sanitize_block")),
                                       ("nvme_format_crypto", caps.get("format_crypto")),
                                       ("nvme_format_erase", caps.get("format"))) if ok] + ["overwrite"]
            if methods[0] == "overwrite":
                grade, why = BEST_EFFORT, WHY["flash_fallback"]
            else:
                why = WHY["nvme"]
        else:
            methods, why = ["sanitize_crypto", "sanitize_block", "overwrite"], WHY["nvme"]
    elif kind == "ssd":
        if context == "linux" and _internal(device) and caps.get("secure_erase"):
            methods = (["ata_erase_enhanced"] if caps.get("enhanced") else []) + ["ata_erase", "overwrite"]
            why = WHY["ssd_linux"]
        else:
            methods, grade = ["overwrite", "overwrite_random"], BEST_EFFORT
            why = WHY["usb_bridge"] if not _internal(device) else (WHY["ssd_linux_none"] if context == "linux"
                                                                   else WHY["mac_flash"] if context == "mac" else WHY["ssd"])
    else:
        methods, grade, why = ["overwrite", "overwrite_random"], BEST_EFFORT, WHY[kind]
    return {"grade": grade, "why": why, "frozen": bool(caps.get("frozen")),
            "verify_default": "full" if kind == "hdd" else "quick",
            "smart_default": kind != "hdd",
            "methods": [{"id": m, **METHODS[m], "recommended": i == 0} for i, m in enumerate(methods)]}


def confirm_code(device: dict) -> str:
    serial = "".join(ch for ch in (device.get("serial") or "") if ch.isalnum())
    return serial[-4:].upper() if len(serial) >= 4 else "ERASE"


# --------------------------------------------------------------------------- jobs

class Cancelled(Exception):
    pass


@dataclass
class Job:
    device: dict
    method: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    phase: str = "preparing"
    phase_label: str = "Preparing"
    done: int = 0
    total: int = 0
    speed: float = 0.0
    state: str = "running"          # running | done | failed | cancelled
    grade: str | None = None
    method_used: str | None = None
    notes: list = field(default_factory=list)
    error: str | None = None
    started: float = field(default_factory=time.time)
    finished: float | None = None
    verify_summary: str = ""
    result: dict | None = None          # extra outcome data (drive check findings)
    cancellable: bool = True
    health: dict | None = None
    caps: dict | None = None
    formatted: str = ""
    auto_format: str = ""           # file system to format with after a successful erase ("" = don't)
    format_label: str = "USB"
    context: str = CONTEXT
    verify: str = "full"            # "full" read-back of every sector, or "quick" sampled check
    smart: bool = False             # skip pieces that are already blank (see smart_pass)
    smart_stats: dict | None = None
    remaining: list = field(default_factory=list)   # passes still to come, for the overall time estimate
    _write_speed: float = 0.0
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def snapshot(self) -> dict:
        m = METHODS.get(self.method_used or self.method, {})
        return {
            "id": self.id, "device": self.device, "method": self.method, "phase": self.phase,
            "phase_label": self.phase_label, "done": self.done, "total": self.total,
            "speed": self.speed, "state": self.state, "grade": self.grade,
            "method_used": self.method_used, "method_title": m.get("title"), "standard": m.get("standard"),
            "notes": self.notes, "error": self.error, "started": self.started,
            "finished": self.finished, "verify_summary": self.verify_summary, "cancellable": self.cancellable,
            "health": self.health, "formatted": self.formatted,
            "eta": (lambda sp, t, d: (max(t - d, 0) / sp) if sp > 0 and t else None)(self.speed, self.total, self.done),
            "eta_total": self.eta_total(), "verify": self.verify, "smart": self.smart, "smart_stats": self.smart_stats,
            "result": self.result,
        }

    def eta_total(self):
        """Time left for the whole job, not just the current pass.

        The erase runs in another thread and changes these numbers while this reads them, so each one
        is read once into a local value (a speed that drops to 0 halfway through used to crash this)."""
        speed, total, done, phase = self.speed, self.total, self.done, self.phase or ""
        if not speed or not total:
            return None
        if phase == "map":
            return max(total - done, 0) / speed      # writing time is only known after mapping
        if phase.startswith("write"):
            self._write_speed = speed
        ws = self._write_speed or speed
        left = max(total - done, 0) / speed
        later = list(self.remaining[1:]) if self.remaining and phase.startswith("write") else []
        for kind, nbytes in later:
            if kind == "write":
                left += nbytes / ws
            elif nbytes:
                left += nbytes / (ws * 2.5)   # reading is usually much faster
            else:
                left += 30
        return left

    def check(self):
        if self._cancel.is_set():
            raise Cancelled()


# --------------------------------------------------------------------------- low level I/O

def _open(path: str, write: bool):
    flags = os.O_RDWR if write else os.O_RDONLY
    flags |= getattr(os, "O_BINARY", 0)
    return os.open(path, flags)


def _drop_cache(fd: int):
    """Make the read-back check read the disk itself, not a copy Linux kept in memory."""
    if hasattr(os, "posix_fadvise"):
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass


def _set_phase(job: Job, phase: str, label: str, total: int, cancellable: bool = True):
    job.phase, job.phase_label, job.done, job.total, job.speed = phase, label, 0, total, 0.0
    job.cancellable = cancellable


def _pump(job: Job, n: int, t0: float):
    job.done += n
    elapsed = time.time() - t0
    if elapsed > 0.2:
        job.speed = job.done / elapsed


def _usable_size(job: Job) -> int:
    size = job.device["size"]
    return size - size % ALIGN if size % ALIGN else size


BLOCK = 16 * 1024 * 1024      # bigger writes: fewer round trips through USB adapters
WORKERS = int(os.environ.get("NIL_WORKERS", "4"))   # writes kept in flight at once
QUICK_SAMPLES = 1500           # regions checked by a quick verification
QUICK_EDGE = 64 * 1024 * 1024  # plus the first and last 64 MB (partition tables, file indexes)


def job_workers(device: dict) -> int:
    """Pen drives, memory cards, hard drives and anything behind a USB adapter are far faster with one
    steady front-to-back stream: requests at different spots make a hard drive seek and make a cheap
    flash controller rewrite whole blocks (10-100x slower). Only internal SSDs gain from several at once."""
    if device.get("kind") in ("nvme", "ssd") and device.get("bus") not in ("USB", "SD", "MMC"):
        return max(1, WORKERS)
    return 1


def _parallel(job: Job, size: int, block: int, work, writes: bool = False, start: int = 0) -> None:
    """Runs work(fd, offset, length) over the whole device with several requests in flight.
    One request at a time leaves USB 3 drives and SSDs idle between requests; a few at once keeps
    them busy. Each worker has its own handle, so their positions never collide."""
    offsets = list(range(start, size, block))
    lock = threading.Lock()
    state = {"next": 0, "error": None}
    t0 = time.time()
    workers = 1 if job.device["demo"] else job_workers(job.device)

    def run():
        fd = _open(job.device["path"], writes)
        try:
            while True:
                with lock:
                    if state["error"] or state["next"] >= len(offsets) or job._cancel.is_set():
                        return
                    off = offsets[state["next"]]
                    state["next"] += 1
                n = min(block, size - off)
                work(fd, off, n)
                with lock:
                    _pump(job, n, t0)
                if job.device["demo"]:
                    time.sleep(DEMO_DELAY * getattr(job, "_demo_weight", 1.0))
        except Exception as e:
            with lock:
                state["error"] = state["error"] or e
        finally:
            if writes:
                try:
                    os.fsync(fd)
                except OSError:
                    pass
            _drop_cache(fd)
            os.close(fd)

    threads = [threading.Thread(target=run, daemon=True) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    job.check()
    if state["error"]:
        raise state["error"]


def write_pass(job: Job, size: int, pattern: str, source=None, label: str | None = None):
    """Writes zeros/random data, or the bytes from `source` (a file object, written in order), over the device."""
    _set_phase(job, f"write_{pattern}", label or ("Writing random data" if pattern == "random" else "Writing zeros"), size)
    block = CHUNK if job.device["demo"] else BLOCK
    if source is not None:
        fd = _open(job.device["path"], True)
        try:
            t0, pos = time.time(), 0
            while pos < size:
                job.check()
                n = min(block, size - pos)
                buf = source.read(n)
                if len(buf) < n:
                    buf += bytes(n - len(buf))
                os.lseek(fd, pos, os.SEEK_SET)
                if os.write(fd, buf) != n:
                    raise IOError(f"The drive stopped accepting data at {pos / 1e9:,.2f} GB")
                pos += n
                _pump(job, n, t0)
                if job.device["demo"]:
                    time.sleep(DEMO_DELAY)
            os.fsync(fd)
            _drop_cache(fd)
        finally:
            os.close(fd)
        return
    zero = bytes(block)

    def write(fd, off, n):
        buf = os.urandom(n) if pattern == "random" else (zero if n == block else bytes(n))
        os.lseek(fd, off, os.SEEK_SET)
        if os.write(fd, buf) != n:
            raise IOError(f"The drive stopped accepting data at {off / 1e9:,.2f} GB")
    _parallel(job, size, block, write, writes=True)


SUB = 1024 * 1024        # skip/erase granularity of the smart erase


def _amount(n: int) -> str:
    return f"{n / 1e9:,.1f} GB" if n >= 1e9 else f"{n / 1e6:,.0f} MB"


def is_blank(data: bytes) -> bool:
    """True if every 1 MB piece is all 0x00 or all 0xFF (how empty flash and wiped disks read).
    Such a piece holds no information, so overwriting it changes nothing anyone can read."""
    n = len(data)
    if data.count(0) == n:
        return True
    for i in range(0, n, SUB):
        piece = data[i:i + SUB]
        if piece.count(0) != len(piece) and piece.count(255) != len(piece):
            return False
    return True


def _dirty_runs(data: bytes) -> list[tuple[int, int]]:
    """(offset, length) runs of 1 MB pieces that hold data, merged when they touch."""
    runs = []
    for i in range(0, len(data), SUB):
        piece = data[i:i + SUB]
        if piece.count(0) == len(piece) or piece.count(255) == len(piece):
            continue
        if runs and runs[-1][0] + runs[-1][1] == i:
            runs[-1] = (runs[-1][0], runs[-1][1] + len(piece))
        else:
            runs.append((i, len(piece)))
    return runs


SWITCH_AFTER = 0.08      # after mapping 8% of the drive...
SWITCH_IF = 0.65         # ...if 65% held data, stop mapping and just overwrite (mapping would only cost time)
GAP = 32 * 1024 * 1024   # blank gaps smaller than this get overwritten too: one long write beats two short ones


def merge_extents(pieces: list[tuple[int, int]], gap: int = GAP) -> list[tuple[int, int]]:
    """Sorted (offset, length) pieces -> few long extents, bridging small blank gaps."""
    out: list[list[int]] = []
    for off, n in sorted(pieces):
        if out and off - (out[-1][0] + out[-1][1]) <= gap:
            out[-1][1] = max(out[-1][1], off + n - out[-1][0])
        else:
            out.append([off, n])
    return [(o, n) for o, n in out]


def _stream(job: Job, extents: list[tuple[int, int]], label: str, phase: str, writing: bool, check=None) -> int:
    """One front-to-back pass over `extents`, a single request at a time, in big blocks.
    Writing: zeros, one flush at the end. Reading: calls check(data) and counts failures."""
    total = sum(n for _, n in extents)
    _set_phase(job, phase, label, total)
    block = CHUNK if job.device["demo"] else BLOCK
    zero = bytes(block)
    bad = 0
    fd = _open(job.device["path"], writing)
    if not writing:
        _drop_cache(fd)
    try:
        t0 = time.time()
        for off, length in extents:
            pos = off
            while pos < off + length:
                job.check()
                n = min(block, off + length - pos)
                os.lseek(fd, pos, os.SEEK_SET)
                if writing:
                    if os.write(fd, zero if n == block else bytes(n)) != n:
                        raise IOError(f"The drive stopped accepting data at {pos / 1e9:,.2f} GB")
                else:
                    data = os.read(fd, n)
                    if len(data) != n or not check(data):
                        bad += 1
                pos += n
                _pump(job, n, t0)
                if job.device["demo"]:
                    time.sleep(DEMO_DELAY * (1 if writing else 0.3))
        if writing:
            os.fsync(fd)
            _drop_cache(fd)
    finally:
        os.close(fd)
    return bad


def smart_pass(job: Job, size: int) -> bool:
    """Smart erase in three front-to-back passes, so the drive only ever sees one steady stream:
      1. Map:   read the whole drive (reading is several times faster than writing on flash) and note
                which 1 MB pieces hold data.
      2. Erase: write zeros over just those pieces, merged into long runs, in order.
      3. Check: read the erased runs back. Blank areas were already checked in step 1, so every
                sector of the drive ends up checked.
    Returns True if every sector ended up blank."""
    block = CHUNK if job.device["demo"] else BLOCK
    _set_phase(job, "map", "Finding where data is (reading is the fast part)", size)
    job.remaining = [("map", size), ("write", 0), ("verify", 0)]
    pieces: list[tuple[int, int]] = []
    dirty_bytes, scanned, blind_from = 0, 0, None
    fd = _open(job.device["path"], False)
    _drop_cache(fd)
    try:
        t0 = time.time()
        while scanned < size:
            job.check()
            n = min(block, size - scanned)
            os.lseek(fd, scanned, os.SEEK_SET)
            data = os.read(fd, n)
            for r_off, r_len in _dirty_runs(data):
                pieces.append((scanned + r_off, r_len))
                dirty_bytes += r_len
            scanned += n
            _pump(job, n, t0)
            if job.device["demo"]:
                time.sleep(DEMO_DELAY * 0.3)
            if scanned >= SWITCH_AFTER * size and dirty_bytes > SWITCH_IF * scanned and scanned < size:
                blind_from = scanned
                break
    finally:
        os.close(fd)

    extents = merge_extents(pieces)
    if blind_from is not None:                     # mostly full: overwrite the rest without mapping it
        extents = merge_extents(extents + [(blind_from, size - blind_from)])
    to_write = sum(n for _, n in extents)
    small = to_write <= 0.25 * size
    verify_full = small or job.verify == "full"
    job.remaining = [("write", to_write), ("verify", to_write if verify_full else 0)]
    if to_write:
        label = ("Erasing the data it found" if blind_from is None else
                 "Overwriting (this drive is mostly full, so mapping the rest would only slow it down)")
        _stream(job, extents, label, "write_zero", True)
    job.remaining = [("verify", to_write if verify_full else 0)]

    if verify_full:
        bad = _stream(job, extents, "Reading back what was erased", "verify", False,
                      check=lambda b: b.count(0) == len(b)) if to_write else 0
        ok = bad == 0
        checked = "every sector checked"
    else:
        ok = _verify_zero(job, size, "quick")
        checked = "erased part checked by sampling"
    job.smart_stats = {"blank": size - to_write, "written": to_write, "bad": 0 if ok else 1,
                       "blind": blind_from is not None}
    extra = "" if blind_from is None else " The drive was mostly full, so most of it was overwritten without mapping."
    job.verify_summary = (f"Smart erase: {_amount(size - to_write)} were already blank, {_amount(to_write)} erased; "
                          f"{checked}" + (", all blank." if ok else ", but some areas didn't read back blank.") + extra)
    return ok


def quick_offsets(size: int, region: int = 1024 * 1024, samples: int = QUICK_SAMPLES) -> list[tuple[int, int]]:
    """Where a quick check reads: the first and last 64 MB, plus evenly spread and random 1 MB regions."""
    # Regions start on 1 MB boundaries, the same grid the blank test uses, so a region never straddles
    # a piece that was skipped (blank 0xFF) and a piece that was erased (zeros).
    out = [(0, min(QUICK_EDGE, size))]
    if size > QUICK_EDGE:
        tail = max(0, size - QUICK_EDGE) // SUB * SUB
        out.append((tail, size - tail))
    rng = random.Random(size)
    span = max(1, size - region)
    spots = {(i * span // samples) // SUB * SUB for i in range(samples // 2)}
    spots |= {rng.randrange(0, span) // SUB * SUB for _ in range(samples - len(spots))}
    out += [(o, min(region, size - o)) for o in sorted(spots)]
    return out


def _verify_zero(job: Job, size: int, mode: str = "full") -> bool:
    bad = {"n": 0}
    lock = threading.Lock()
    if mode == "quick":
        regions = quick_offsets(size)
        total = sum(n for _, n in regions)
        _set_phase(job, "verify", f"Checking {len(regions):,} regions across the drive", total)
        fd = _open(job.device["path"], False)
        _drop_cache(fd)
        try:
            t0 = time.time()
            for off, n in regions:
                job.check()
                os.lseek(fd, off, os.SEEK_SET)
                data = os.read(fd, n)
                if len(data) != n or not is_blank(data):
                    bad["n"] += 1
                _pump(job, n, t0)
        finally:
            os.close(fd)
        job.verify_summary = (f"Quick check: {len(regions):,} regions ({_amount(total)}, including the start and "
                              f"end of the drive) read back, all blank." if bad["n"] == 0 else
                              f"Quick check: {bad['n']} region(s) did not read back as zero.")
        return bad["n"] == 0

    _set_phase(job, "verify", "Reading back every sector", size)
    block = CHUNK if job.device["demo"] else BLOCK
    zero = bytes(block)

    def read(fd, off, n):
        os.lseek(fd, off, os.SEEK_SET)
        data = os.read(fd, n)
        if len(data) != n or (data != (zero if n == block else bytes(n)) and not is_blank(data)):
            with lock:
                bad["n"] += 1
    _parallel(job, size, block, read)
    job.verify_summary = (f"Full read-back: {size:,} bytes checked, all blank."
                          if bad["n"] == 0 else f"Full read-back: {bad['n']} region(s) did not read back as zero.")
    return bad["n"] == 0


def _sample(path: str, offsets: list[int]) -> list[bytes]:
    fd = _open(path, False)
    _drop_cache(fd)
    try:
        out = []
        for off in offsets:
            os.lseek(fd, off, os.SEEK_SET)
            out.append(os.read(fd, SAMPLE))
        return out
    finally:
        os.close(fd)


# --------------------------------------------------------------------------- platform prep

def _prepare(job: Job):
    d = job.device
    if d["demo"]:
        return
    if SYSTEM == "Windows":
        from . import winprep
        winprep.free_disk(d)
    elif SYSTEM == "Darwin":
        from . import macdisk
        macdisk.unmount(d)
    else:
        from . import linux_disk
        linux_disk.unmount_all(d["path"])


def _finish_platform(job: Job):
    d = job.device
    if d["demo"]:
        return
    if SYSTEM == "Windows":
        from . import winprep
        winprep.release_disk(d)


# --------------------------------------------------------------------------- strategies

def _run_overwrite(job: Job, random_first: bool) -> str:
    d = job.device
    if not d["demo"] and job.context == "linux" and d["kind"] == "hdd" and _internal(d):
        from . import linux_disk
        _set_phase(job, "prepare", "Checking for a hidden area on the disk", 1, cancellable=False)
        note = linux_disk.open_hpa(d["path"])
        if note:
            job.notes.append(note)
            d["size"] = linux_disk.device_size(d["path"]) or d["size"]
    size = _usable_size(job)
    if job.smart and not random_first:
        if not d["demo"] and job.context == "linux" and d["kind"] in ("usb", "sd", "ssd"):
            # Nil Boot: memory cards in a built-in slot (and the few USB drives that support it) have an
            # erase/discard command that clears the whole card in seconds. Whatever it leaves behind, the
            # smart pass below finds and overwrites, so nothing depends on trusting it.
            from . import linux_disk
            _set_phase(job, "prepare", "Asking the card to erase itself", 1, cancellable=False)
            if linux_disk.run(["blkdiscard", "-f", d["path"]], timeout=600, check=False) is not None:
                job.notes.append("Nil first asked the drive to erase itself with its own erase command, then "
                                 "checked every sector.")
        ok = smart_pass(job, size)
        if ok and d["kind"] == "hdd" and "sampling" in job.verify_summary:
            job.notes.append("Part of the drive was checked with a quick sample, so this is graded Best-effort.")
            return BEST_EFFORT
        return VERIFIED if ok else FAILED
    passes = (["random"] if random_first else []) + ["zero"]
    job.remaining = [("write", size)] * len(passes) + [("verify", size if job.verify == "full" else 0)]
    for p in passes:
        write_pass(job, size, p)
        job.remaining.pop(0)
    ok = _verify_zero(job, size, job.verify)
    if ok and job.verify == "quick" and d["kind"] == "hdd":
        job.notes.append("Checked with a quick sample instead of a full read-back, so this is graded Best-effort.")
        return BEST_EFFORT
    return VERIFIED if ok else FAILED


def _firmware(job: Job, method: str):
    """Runs one firmware erase method. Blocks; can't be cancelled once the drive has started."""
    d = job.device
    _set_phase(job, "sanitize", "The drive's firmware is erasing every cell", 100, cancellable=False)
    progress = lambda p: setattr(job, "done", int(p))
    if d["demo"]:
        size = _usable_size(job)
        step = size // 100 - (size // 100) % ALIGN
        fd = _open(d["path"], True)
        try:
            for i in range(100):
                os.lseek(fd, i * step, os.SEEK_SET)
                os.write(fd, os.urandom(step if i < 99 else size - 99 * step))
                time.sleep(0.03)
                job.done = i + 1
        finally:
            os.close(fd)
        return
    if SYSTEM == "Windows":
        from . import firmware_win
        if method not in ("sanitize_crypto", "sanitize_block"):
            raise RuntimeError("Not available on Windows")
        firmware_win.sanitize_nvme(d["path"], firmware_win.SANITIZE_CRYPTO_ERASE if method == "sanitize_crypto"
                                   else firmware_win.SANITIZE_BLOCK_ERASE)
        job.done = 100
        return
    from . import linux_disk
    if method in ("sanitize_crypto", "sanitize_block"):
        linux_disk.nvme_sanitize(d["path"], method == "sanitize_crypto", progress)
    elif method in ("nvme_format_crypto", "nvme_format_erase"):
        linux_disk.nvme_format(d["path"], crypto=method == "nvme_format_crypto")
        job.done = 100
    else:
        info = linux_disk.ata_info(d["path"])
        if info["frozen"]:
            job.phase_label = "Unfreezing the drive (the screen may go dark for a few seconds)"
            if not linux_disk.unfreeze(d["path"]):
                raise RuntimeError("The computer keeps the drive's security frozen")
            job.phase_label = "The drive's firmware is erasing every cell"
        enhanced = method == "ata_erase_enhanced"
        linux_disk.ata_secure_erase(d["path"], enhanced, info["minutes_enhanced" if enhanced else "minutes"], progress)


def _run_firmware(job: Job, method: str) -> str:
    d = job.device
    size = _usable_size(job)
    rng = random.Random(job.id)
    offsets = sorted({rng.randrange(0, max(1, size - SAMPLE)) // ALIGN * ALIGN for _ in range(256)})
    before = _sample(d["path"], offsets)
    _firmware(job, method)
    _set_phase(job, "verify", "Comparing samples before and after", len(offsets))
    after = _sample(d["path"], offsets)
    job.done = len(offsets)
    meaningful = [(b, a) for b, a in zip(before, after) if any(b)]
    unchanged = sum(1 for b, a in meaningful if b == a)
    if not meaningful:
        job.verify_summary = f"{len(offsets)} sample regions read back; the drive held no data to compare."
        return VERIFIED
    job.verify_summary = (f"{len(meaningful)} sampled regions that held data: "
                          f"{len(meaningful) - unchanged} changed, {unchanged} unchanged.")
    return VERIFIED if unchanged == 0 else FAILED


def chain_for(method: str, plan_methods: list[str]) -> list[str]:
    """The chosen method, then the weaker ones the plan offers after it, ending with overwrite."""
    if method not in FIRMWARE:
        return [method]
    rest = plan_methods[plan_methods.index(method) + 1:] if method in plan_methods else []
    chain = [method] + [m for m in rest if m in FIRMWARE]
    return chain + ["overwrite"]


def run_job(job: Job):
    from . import health as health_mod
    d = job.device
    try:
        if job.health is None:
            _set_phase(job, "health", "Checking the drive's health", 1, cancellable=False)
            job.health = health_mod.read(d)
        plan = plan_for(d, job.context, job.caps, job.health)
        _set_phase(job, "prepare", "Getting the drive ready", 1, cancellable=False)
        _prepare(job)
        last_error = None
        for m in chain_for(job.method, [x["id"] for x in plan["methods"]]):
            try:
                job.method_used = m
                if m in FIRMWARE:
                    result = _run_firmware(job, m)
                else:
                    result = _run_overwrite(job, m == "overwrite_random")
                    if result == VERIFIED and d["kind"] != "hdd":
                        result = BEST_EFFORT
                        job.notes.append(WHY["flash_fallback"] if job.method in FIRMWARE else plan["why"])
                    elif result == VERIFIED and job.method in FIRMWARE:
                        job.notes.append("The drive refused its firmware erase, so Nil overwrote every sector instead.")
                job.grade = result
                break
            except Cancelled:
                raise
            except Exception as e:
                last_error = e
                job.notes.append(f"{METHODS[m]['title']} didn't work: {e}")
        else:
            raise last_error or RuntimeError("No method succeeded")

        if job.grade == VERIFIED and job.method_used in ("overwrite", "overwrite_random"):
            # A Verified overwrite rests on the drive being a real hard drive with nothing hidden.
            if d.get("chosen_by_user") and d.get("detected_kind") != "hdd":
                job.grade = BEST_EFFORT
                job.notes.append(WHY["unconfirmed_hdd"])
            elif (job.health or {}).get("reallocated"):
                job.grade = BEST_EFFORT
                job.notes.append(job.health["warnings"][0])
        if job.grade != FAILED and job.auto_format:
            # Leave the drive ready to use: one partition, freshly formatted (an erased drive is
            # "unallocated" space that Windows can't use until it's formatted).
            from . import fmt
            _set_phase(job, "format", f"Making it ready to use (formatting as {job.auto_format})", 1, cancellable=False)
            try:
                job.formatted = fmt.format_drive(d, job.auto_format, job.format_label)
            except Exception as e:
                job.notes.append(f"The erase worked, but formatting afterwards didn't ({e}). "
                                 "Use Format on the result screen, or format it in Windows.")
        job.state = "done" if job.grade != FAILED else "failed"
        if job.grade == FAILED:
            job.error = "Verification failed. Do not sell or give away this device yet."
    except Cancelled:
        job.state, job.grade = "cancelled", FAILED
        job.error = "Stopped by you. The drive is partly wiped and must not be treated as clean."
    except Exception as e:
        job.state, job.grade, job.error = "failed", FAILED, str(e)
    finally:
        try:
            _finish_platform(job)
        finally:
            job.finished = time.time()


def fingerprint(job_snapshot: dict) -> str:
    keys = ("id", "method_used", "grade", "started", "finished", "verify_summary")
    d = job_snapshot["device"]
    blob = "|".join(str(job_snapshot.get(k)) for k in keys) + \
        f"|{d.get('model', '')}|{d.get('serial', '')}|{d.get('size', '')}"
    return hashlib.sha256(blob.encode()).hexdigest()


PEEK_SAMPLES = 400
PEEK_READ = 64 * 1024


def peek(path: str, size: int, samples: int = PEEK_SAMPLES) -> list[int]:
    """Look inside a drive without changing anything: read a small piece at evenly spread spots and
    report 1 where there's data, 0 where it's blank. This is what the drive map shows."""
    out = []
    fd = _open(path, False)
    _drop_cache(fd)
    try:
        for i in range(samples):
            off = (i * max(0, size - PEEK_READ) // max(1, samples - 1)) // ALIGN * ALIGN
            os.lseek(fd, off, os.SEEK_SET)
            data = os.read(fd, PEEK_READ)
            cut = min(len(data), SUB - off % SUB)     # judge each side of a 1 MB boundary on its own
            parts = [data[:cut], data[cut:]]
            out.append(0 if all(p.count(0) == len(p) or p.count(255) == len(p) for p in parts) else 1)
    finally:
        os.close(fd)
    return out
