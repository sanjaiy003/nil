"""Windows-only plumbing around a wipe: freeing the disk, bringing it back, keeping the PC awake."""
from __future__ import annotations

import json
import os
import platform
import subprocess
import tempfile

SYSTEM = platform.system()
from .paths import root as _root  # noqa: E402
STATE_DIR = _root()
OFFLINE_FILE = os.path.join(STATE_DIR, "offline-disks.json")


def ps(cmd: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                          timeout=timeout, creationflags=0x08000000)


def _remember_offline(number: int, serial: str, add: bool):
    os.makedirs(STATE_DIR, exist_ok=True)
    try:
        items = json.load(open(OFFLINE_FILE))
    except Exception:
        items = []
    items = [i for i in items if i.get("number") != number]
    if add:
        items.append({"number": number, "serial": serial})
    json.dump(items, open(OFFLINE_FILE, "w"))


def restore_offline_disks() -> list[int]:
    """If Nil was closed or the PC restarted mid-wipe, disks it took offline come back online."""
    if SYSTEM != "Windows":
        return []
    try:
        items = json.load(open(OFFLINE_FILE))
    except Exception:
        return []
    for i in items:
        ps(f"Set-Disk -Number {int(i['number'])} -IsOffline $false -ErrorAction SilentlyContinue")
    try:
        os.remove(OFFLINE_FILE)
    except OSError:
        pass
    return [i["number"] for i in items]


def partition_count(number: int) -> int:
    r = ps(f"(Get-Partition -DiskNumber {number} -ErrorAction SilentlyContinue | Measure-Object).Count")
    try:
        return int((r.stdout or "0").strip() or 0)
    except ValueError:
        return 0


def free_disk(device: dict) -> None:
    """Remove every partition so Windows lets Nil write to the whole disk. Raises before any data
    is written if the disk can't be freed, instead of failing half-way with 'Access denied'."""
    n = int(device["number"])
    ps(f"Set-Disk -Number {n} -IsReadOnly $false -ErrorAction SilentlyContinue")
    ps(f"Clear-Disk -Number {n} -RemoveData -RemoveOEM -Confirm:$false -ErrorAction SilentlyContinue", timeout=300)
    if partition_count(n):
        # Clear-Disk refuses some removable media; diskpart's "clean" doesn't.
        script = os.path.join(tempfile.gettempdir(), f"nil-clean-{n}.txt")
        with open(script, "w") as f:
            f.write(f"select disk {n}\nclean\n")
        subprocess.run(["diskpart", "/s", script], capture_output=True, timeout=300, creationflags=0x08000000)
        os.remove(script)
    if partition_count(n):
        raise RuntimeError("Windows wouldn't release this drive (a program may be using it). "
                           "Close any windows showing its files and try again. Nothing was erased.")
    if not device.get("removable"):   # removable media can't be taken offline, and doesn't need to be
        _remember_offline(n, device.get("serial", ""), True)
        ps(f"Set-Disk -Number {n} -IsOffline $true -ErrorAction SilentlyContinue")


def release_disk(device: dict) -> None:
    n = int(device["number"])
    ps(f"Set-Disk -Number {n} -IsOffline $false -ErrorAction SilentlyContinue")
    _remember_offline(n, device.get("serial", ""), False)


_awake = {"n": 0, "proc": None}


def keep_awake(on: bool) -> None:
    """Stop the computer sleeping during an hours-long wipe (Windows, macOS and Linux)."""
    if SYSTEM != "Windows":
        import shutil
        _awake["n"] += 1 if on else -1
        if _awake["n"] > 0 and _awake["proc"] is None:
            if SYSTEM == "Darwin":
                cmd = ["caffeinate", "-dimsu", "-w", str(os.getpid())]
            elif shutil.which("systemd-inhibit"):
                cmd = ["systemd-inhibit", "--what=sleep:idle", "--who=Nil", "--why=Erasing a drive", "sleep", "infinity"]
            else:
                return
            try:
                _awake["proc"] = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        elif _awake["n"] <= 0 and _awake["proc"] is not None:
            _awake["proc"].terminate()
            _awake["proc"], _awake["n"] = None, 0
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
