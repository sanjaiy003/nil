"""A cheap fingerprint of what's plugged in, so the interface can notice a drive or phone being
connected or removed within a couple of seconds, without running the full (slower) device scan."""
from __future__ import annotations

import os
import platform
import subprocess

SYSTEM = platform.system()


def _windows_disks() -> tuple[str, int]:
    """Which \\\\.\\PhysicalDriveN exist, plus the drive-letter bitmask. Opening a disk with no access
    rights is instant and needs no administrator rights."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = ctypes.c_void_p
    invalid = ctypes.c_void_p(-1).value
    present = []
    for n in range(32):
        h = k32.CreateFileW(rf"\\.\PhysicalDrive{n}", 0, 0x1 | 0x2, None, 3, 0, None)
        if h not in (None, invalid):
            present.append(n)
            k32.CloseHandle(ctypes.c_void_p(h))
    return f"{present}|{k32.GetLogicalDrives()}", len(present)


def _linux_disks() -> tuple[str, int]:
    try:
        names = sorted(n for n in os.listdir("/sys/block") if not n.startswith(("loop", "ram", "zram", "sr")))
        return ",".join(names), len(names)
    except OSError:
        return "", 0


def _mac_disks() -> tuple[str, int]:
    """macOS: whole disks appear as /dev/diskN (slices as diskNsM)."""
    import re
    names = sorted(n for n in os.listdir("/dev") if re.fullmatch(r"disk\d+", n))
    return "|".join(names), len(names)


def _phones() -> str:
    from .phone import _tool
    out = []
    flags = 0x08000000 if SYSTEM == "Windows" else 0
    for tool, args in (("adb", ["devices"]), ("idevice_id", ["-l"])):
        exe = _tool(tool)
        if not exe:
            continue
        try:
            r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=4, creationflags=flags)
            out.append(" ".join(sorted(r.stdout.split()[4 if tool == "adb" else 0:])))
        except Exception:
            pass
    return "|".join(out)


def signature(demo: bool, phones: bool = True) -> str:
    return state(demo, phones)[0]


def state(demo: bool, phones: bool = True) -> tuple[str, int | None]:
    """(fingerprint, number of disks the system has right now). The count lets the interface keep
    refreshing until the full drive list has caught up with a drive that was just plugged in."""
    test = os.environ.get("NIL_TEST_SIG_FILE")      # lets tests simulate plugging a drive in
    if test:
        try:
            return open(test).read().strip(), None
        except OSError:
            pass
    if demo:
        return "demo", None
    disks, count = (_windows_disks() if SYSTEM == "Windows" else _mac_disks() if SYSTEM == "Darwin" else _linux_disks())
    return disks + ("#" + _phones() if phones else ""), count
