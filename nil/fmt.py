"""Format a drive after it's been wiped, so the buyer gets a pen drive or card that just works."""
from __future__ import annotations

import os
import platform
import subprocess
import time

SYSTEM = platform.system()
FILESYSTEMS = {"exFAT": "Works on Windows, Mac, phones, TVs and cameras", "FAT32": "Oldest devices (car stereos); files up to 4 GB",
               "NTFS": "Windows only"}


def suggest(device: dict) -> str:
    return "exFAT" if device.get("removable") or device.get("kind") in ("usb", "sd") else "NTFS"


def format_drive(device: dict, fs: str, label: str) -> str:
    if fs not in FILESYSTEMS:
        raise ValueError("Unknown file system")
    label = "".join(c for c in (label or "").upper() if c.isalnum() or c in " -_")[:11] or "USB"
    size = device.get("display_size") or device.get("size") or 0
    if fs == "FAT32" and size > 32 * 10**9 and SYSTEM == "Windows":
        raise ValueError("Windows can only make FAT32 on drives up to 32 GB. Choose exFAT instead.")
    if device.get("demo"):
        time.sleep(1.2)
        return f"Formatted as {fs} with the name {label}."
    if SYSTEM == "Darwin":
        from . import macdisk
        macdisk.format_disk(device, fs, label)
        return f"Formatted as {fs} with the name {label}."
    if SYSTEM == "Windows":
        n = int(device["number"])
        style = "MBR" if size < 2 * 10**12 else "GPT"
        cmd = (f"$ErrorActionPreference='Stop'; Set-Disk -Number {n} -IsOffline $false; "
               f"Initialize-Disk -Number {n} -PartitionStyle {style} -ErrorAction SilentlyContinue; "
               f"New-Partition -DiskNumber {n} -UseMaximumSize -AssignDriveLetter | "
               f"Format-Volume -FileSystem {fs} -NewFileSystemLabel '{label}' -Confirm:$false | Out-Null")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                           timeout=600, creationflags=0x08000000)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or "Formatting failed").strip().splitlines()[-1])
        return f"Formatted as {fs} with the name {label}."
    # Linux / Nil Boot
    path = device["path"]
    run = lambda *c: subprocess.run(list(c), capture_output=True, text=True, timeout=600, check=True)
    run("parted", "-s", path, "mklabel", "msdos" if size < 2 * 10**12 else "gpt")
    run("parted", "-s", "-a", "optimal", path, "mkpart", "primary", "1MiB", "100%")
    run("partprobe", path)
    time.sleep(1)
    part = path + ("p1" if path[-1].isdigit() else "1")
    if fs == "exFAT":
        run("mkfs.exfat", "-L", label, part)
    elif fs == "FAT32":
        run("mkfs.vfat", "-F", "32", "-n", label, part)
    else:
        run("mkfs.ntfs", "-Q", "-L", label, part)
    return f"Formatted as {fs} with the name {label}."
