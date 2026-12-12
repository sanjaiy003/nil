"""Storage device discovery.

Every device is a plain dict so it can cross the Python <-> UI bridge. Main keys:

    id            stable across refreshes and re-plugging (built from serial, model and size)
    name, model   friendly name and the exact model string the drive reports
    serial, firmware, size, bus, path, number (Windows disk number)
    kind, detected_kind, confidence, evidence      see detect.py
    volumes       [{letter, label, fs, size, used}]  what's on it, so people recognise the drive
    protected     reason string when Nil must never wipe it, else ""
    demo          True for demo drives backed by temp files
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile

from . import detect

SYSTEM = platform.system()

KIND_LABEL = {
    "hdd": "Hard drive",
    "ssd": "SATA SSD",
    "nvme": "NVMe SSD",
    "usb": "Pen drive",
    "sd": "SD / memory card",
}


def label(kind) -> str:
    return KIND_LABEL.get(kind, "Unknown type")


def _run(cmd: list[str], timeout: int = 30) -> str:
    flags = 0x08000000 if SYSTEM == "Windows" else 0  # CREATE_NO_WINDOW
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or f"{cmd[0]} failed")
    return out.stdout


def _as_list(data):
    if data is None:
        return []
    return data if isinstance(data, list) else [data]


def _text(v) -> str:
    return str(v).strip() if v is not None else ""


def stable_id(serial: str, model: str, size: int, fallback: str) -> str:
    """Disk numbers move when things are re-plugged; serial+model+size don't."""
    key = f"{serial}|{model}|{size}" if serial else f"{fallback}|{model}|{size}"
    return "drv-" + hashlib.sha1(key.encode()).hexdigest()[:12]


# --------------------------------------------------------------------------- Windows

_WIN_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
Update-HostStorageCache
$p = Get-PhysicalDisk | Select-Object DeviceId,FriendlyName,Model,Manufacturer,MediaType,BusType,SpindleSpeed,Size,SerialNumber,FirmwareVersion
$d = Get-Disk | Select-Object Number,IsBoot,IsSystem,IsOffline,Model,SerialNumber,PartitionStyle
$w = Get-CimInstance Win32_DiskDrive | Select-Object Index,Model,PNPDeviceID,InterfaceType,MediaType,SerialNumber
$parts = Get-Partition | Select-Object DiskNumber,DriveLetter,Size,AccessPaths,Type
$vols = Get-Volume | Select-Object Path,DriveLetter,FileSystemLabel,FileSystem,Size,SizeRemaining
$page = Get-CimInstance Win32_PageFileUsage | Select-Object Name
@{phys=@($p);disks=@($d);wmi=@($w);parts=@($parts);vols=@($vols);page=@($page);sysdrive=$env:SystemDrive} | ConvertTo-Json -Depth 4 -Compress
"""


def _windows_volumes(raw: dict) -> dict[str, list[dict]]:
    vols = _as_list(raw.get("vols"))
    by_path = {_text(v.get("Path")).lower(): v for v in vols if v.get("Path")}
    out: dict[str, list[dict]] = {}
    for part in _as_list(raw.get("parts")):
        disk = str(part.get("DiskNumber"))
        letter = _text(part.get("DriveLetter")).strip("\x00")
        vol = next((by_path[a.lower()] for a in _as_list(part.get("AccessPaths")) if a and a.lower() in by_path), None)
        if vol is None and letter:
            vol = next((v for v in vols if _text(v.get("DriveLetter")) == letter), None)
        size = int((vol or {}).get("Size") or part.get("Size") or 0)
        free = int((vol or {}).get("SizeRemaining") or 0)
        out.setdefault(disk, []).append({
            "letter": letter if letter.isalpha() else "",
            "label": _text((vol or {}).get("FileSystemLabel")),
            "fs": _text((vol or {}).get("FileSystem")),
            "size": size,
            "used": max(0, size - free) if vol else None,
        })
    return out


def _protected_letters(raw: dict, guard_self: bool = True) -> dict[str, str]:
    letters = {}
    sysdrive = _text(raw.get("sysdrive")).rstrip(":\\").upper()
    if sysdrive:
        letters[sysdrive] = "Windows is installed on it"
    for pf in _as_list(raw.get("page")):
        n = _text(pf.get("Name"))
        if len(n) > 1 and n[1] == ":":
            letters.setdefault(n[0].upper(), "Windows keeps its page file on it")
    exe = os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)
    if guard_self and len(exe) > 1 and exe[1] == ":":
        letters.setdefault(exe[0].upper(), "Nil itself is running from it")
    return letters


GUARD_LETTERS: dict[str, str] = {}   # drive letters Nil must never format or delete, from the last scan


def windows_from_raw(raw: dict, guard_self: bool = True) -> list[dict]:
    """Turn the PowerShell JSON into device dicts. Separate from the OS call so it's testable."""
    disks = {str(d.get("Number")): d for d in _as_list(raw.get("disks"))}
    wmi = {str(w.get("Index")): w for w in _as_list(raw.get("wmi"))}
    volumes = _windows_volumes(raw)
    guard = _protected_letters(raw, guard_self)
    GUARD_LETTERS.clear()
    GUARD_LETTERS.update(guard)
    out = []
    for p in _as_list(raw.get("phys")):
        num = str(p.get("DeviceId"))
        d, w = disks.get(num, {}), wmi.get(num, {})
        pnp = _text(w.get("PNPDeviceID"))
        model, model_notes = detect.best_model(_text(p.get("Model")) or _text(p.get("FriendlyName")),
                                               _text(d.get("Model")), _text(w.get("Model")), pnp)
        bus = _text(p.get("BusType")).upper()
        up = pnp.upper()
        # Get-PhysicalDisk can say "SCSI"/"RAID" for USB bridges; the PNP id tells the truth.
        if up.startswith(("USBSTOR", "UAS", "USB\\")) and bus not in ("USB", "NVME"):
            bus = "USB"
        if up.startswith("SD\\") or "SDMMC" in up:
            bus = "SD"
        try:
            spindle = int(p.get("SpindleSpeed")) if p.get("SpindleSpeed") is not None else None
        except (TypeError, ValueError):
            spindle = None
        size = int(p.get("Size") or 0)
        names = " ".join([model, _text(p.get("FriendlyName")), _text(w.get("Model")), detect.pnp_names(pnp)])
        c = detect.classify(bus, _text(p.get("MediaType")), spindle, size, names)
        serial = _text(p.get("SerialNumber")) or _text(d.get("SerialNumber")) or _text(w.get("SerialNumber"))
        vols = volumes.get(num, [])
        protected = ""
        if d.get("IsBoot") or d.get("IsSystem"):
            protected = "Windows is running from it"
        else:
            hit = next((guard[v["letter"].upper()] for v in vols if v["letter"] and v["letter"].upper() in guard), "")
            protected = hit
        name = detect.name_with_real_capacity(detect.friendly_name(model), size)
        if c["kind"] == "sd" and detect.GENERIC.search(name):
            name = "Memory card in a USB reader"
        out.append({
            "id": stable_id(serial, model, size, f"win{num}"), "number": int(num), "name": name, "model": model,
            "serial": serial, "firmware": _text(p.get("FirmwareVersion")), "size": size, "bus": bus,
            "kind": c["kind"], "detected_kind": c["kind"], "confidence": c["confidence"],
            "evidence": c["evidence"] + model_notes, "volumes": vols, "offline": bool(d.get("IsOffline")),
            "path": rf"\\.\PhysicalDrive{num}", "protected": protected, "is_system": bool(protected),
            "removable": bus in ("USB", "SD", "MMC"), "demo": False,
        })
    return out


def _windows_devices() -> list[dict]:
    return windows_from_raw(json.loads(_run(["powershell", "-NoProfile", "-Command", _WIN_SCRIPT], timeout=60)))


# --------------------------------------------------------------------------- Linux (Nil Boot, and development)

NIL_LABELS = {"NILBOOT", "NILEFI", "NILCERTS"}


def nil_stick_names(raw: dict) -> set[str]:
    """Disks that are a Nil boot pen drive, recognised by their own partition labels. This works
    whether or not the stick is still mounted (with "copy to memory" it isn't)."""
    out = set()
    for d in raw.get("blockdevices", []):
        labels = {(d.get("label") or "").upper()} | {(c.get("label") or "").upper() for c in d.get("children") or []}
        if labels & NIL_LABELS:
            out.add(d["name"])
    return out


def boot_medium_disks() -> set[str]:
    """Disks holding the running Nil Boot stick, or the running system's root."""
    try:
        raw = json.loads(_run(["lsblk", "-J", "-o", "NAME,LABEL,TYPE"]))
    except Exception:
        raw = {}
    disks = nil_stick_names(raw)
    try:
        for line in open("/proc/mounts"):
            dev, mnt = line.split()[:2]
            if mnt not in ("/cdrom", "/run/live/medium", "/", "/boot", "/boot/efi", "/media/nil-certs"):
                continue
            name = os.path.basename(os.path.realpath(dev))
            link = os.path.realpath(f"/sys/class/block/{name}")
            if not dev.startswith("/dev/") or not os.path.exists(link):
                continue            # tmpfs, overlay, /dev/shm: not a disk
            disks.add(os.path.basename(os.path.dirname(link)) if os.path.exists(f"{link}/partition") else name)
    except OSError:
        pass
    return disks


def linux_from_raw(raw: dict, guard: set[str] | None = None, live: bool = False) -> list[dict]:
    guard = guard or set()
    devices = []
    for d in raw.get("blockdevices", []):
        if d.get("type") != "disk" or d["name"].startswith(("loop", "ram", "zram", "sr")):
            continue
        tran = (d.get("tran") or "").upper()
        if d["name"].startswith("nvme"):
            tran = "NVME"
        elif d["name"].startswith("mmcblk"):
            tran = "SD"
        rota = str(d.get("rota")) in ("1", "True", "true")
        vendor, mdl = (d.get("vendor") or "").strip(), (d.get("model") or "").strip().replace("_", " ")
        if vendor.upper() in ("ATA", "NVME", "USB", "GENERIC"):
            vendor = ""
        model = mdl if vendor and vendor.lower() in mdl.lower() else " ".join(x for x in (vendor, mdl) if x) or d["name"]
        size = int(d.get("size") or 0)
        media = "HDD" if rota else ("SSD" if tran in ("SATA", "ATA", "SAS", "NVME") else "")
        c = detect.classify(tran, media, 7200 if rota and tran != "USB" else (0 if not rota and tran != "USB" else None),
                            size, model)
        if rota and tran in ("SATA", "ATA", "SAS"):
            c["evidence"] = [e.replace("7,200 RPM", "rotational") for e in c["evidence"]]
        vols, mounts = [], []
        for ch in d.get("children") or []:
            mps = [m for m in (ch.get("mountpoints") or [ch.get("mountpoint")]) if m]
            mounts += mps
            vols.append({"letter": "", "label": ch.get("label") or "", "fs": ch.get("fstype") or "",
                         "size": int(ch.get("size") or 0), "used": int(ch["fsused"]) if ch.get("fsused") else None,
                         "mount": next((m for m in mps if m.startswith("/")), "")})
        protected = ""
        if d["name"] in guard:
            protected = "This is the Nil boot pen drive" if live else "The running system is on it"
        elif not live and any(m in ("/", "/boot", "/boot/efi", "[SWAP]") for m in mounts):
            protected = "The running system is on it"
        serial = (d.get("serial") or "").strip()
        devices.append({
            "id": stable_id(serial, model, size, d["name"]),
            "name": detect.name_with_real_capacity(detect.friendly_name(model), size), "model": model,
            "serial": serial, "firmware": (d.get("rev") or "").strip(), "size": size, "bus": tran or "UNKNOWN",
            "kind": c["kind"], "detected_kind": c["kind"], "confidence": c["confidence"], "evidence": c["evidence"],
            "volumes": vols, "offline": False, "path": f"/dev/{d['name']}", "protected": protected,
            "is_system": bool(protected), "removable": str(d.get("rm")) in ("1", "True", "true") or tran == "USB",
            "demo": False,
        })
    return devices


def is_live() -> bool:
    return os.path.exists("/cdrom/.disk/info") or os.environ.get("NIL_BOOT") == "1"


def _linux_devices() -> list[dict]:
    raw = json.loads(_run(["lsblk", "-J", "-b", "-o",
                           "NAME,MODEL,VENDOR,SERIAL,REV,SIZE,ROTA,TRAN,TYPE,RM,LABEL,FSTYPE,FSUSED,MOUNTPOINTS"]))
    return linux_from_raw(raw, boot_medium_disks() | nil_stick_names(raw), live=is_live())


# --------------------------------------------------------------------------- Demo

DEMO_DIR = os.path.join(tempfile.gettempdir(), "nil-demo")
DEMO_BACKING = 48 * 1024 * 1024  # each demo "drive" is a real 48 MB file that really gets wiped

# Realistic raw data, as Windows would report it, run through the same detection as real drives.
_DEMO_RAW = {
    "phys": [
        {"DeviceId": "0", "FriendlyName": "Samsung SSD 970 EVO Plus 500GB", "Model": "Samsung SSD 970 EVO Plus 500GB",
         "MediaType": "SSD", "BusType": "NVMe", "SpindleSpeed": 0, "Size": 500107862016,
         "SerialNumber": "S4EWNX0R512", "FirmwareVersion": "2B2QEXM7"},
        {"DeviceId": "1", "FriendlyName": "WDC WD10EZEX-08WN4A0", "Model": "WDC WD10EZEX-08WN4A0",
         "MediaType": "HDD", "BusType": "SATA", "SpindleSpeed": 7200, "Size": 1000204886016,
         "SerialNumber": "WD-WCC6Y4KJ7", "FirmwareVersion": "01.01A01"},
        {"DeviceId": "2", "FriendlyName": "CT250MX500SSD1", "Model": "CT250MX500SSD1",
         "MediaType": "SSD", "BusType": "SATA", "SpindleSpeed": 0, "Size": 250059350016,
         "SerialNumber": "2038E4B1C2D9", "FirmwareVersion": "M3CR033"},
        {"DeviceId": "3", "FriendlyName": "SanDisk Cruzer Blade", "Model": "Cruzer Blade",
         "MediaType": "Unspecified", "BusType": "USB", "SpindleSpeed": 4294967295, "Size": 32015679488,
         "SerialNumber": "4C530001230811", "FirmwareVersion": "1.00"},
        {"DeviceId": "4", "FriendlyName": "Generic- SD/MMC", "Model": "SD/MMC",
         "MediaType": "Unspecified", "BusType": "USB", "SpindleSpeed": 4294967295, "Size": 63864569856,
         "SerialNumber": "000000001206", "FirmwareVersion": "1.00"},
        {"DeviceId": "5", "FriendlyName": "Generic External", "Model": "Generic External",
         "MediaType": "Unspecified", "BusType": "USB", "SpindleSpeed": 4294967295, "Size": 1000204886016,
         "SerialNumber": "DD5641988394B", "FirmwareVersion": "0508"},
        {"DeviceId": "6", "FriendlyName": "KINGSTON SNV2S1000G", "Model": "KINGSTON SNV2S1000G",
         "MediaType": "SSD", "BusType": "NVMe", "SpindleSpeed": 0, "Size": 1000204886016,
         "SerialNumber": "50026B76", "FirmwareVersion": "SBM02103"},
    ],
    "disks": [{"Number": i, "IsBoot": i == 6, "IsSystem": i == 6} for i in range(7)],
    "wmi": [
        {"Index": 3, "Model": "SanDisk Cruzer Blade USB Device",
         "PNPDeviceID": "USBSTOR\\DISK&VEN_SANDISK&PROD_CRUZER_BLADE&REV_1.00\\4C530001230811&0"},
        {"Index": 4, "Model": "Generic- SD/MMC USB Device",
         "PNPDeviceID": "USBSTOR\\DISK&VEN_GENERIC-&PROD_SD/MMC&REV_1.00\\000000001206&0"},
        {"Index": 5, "Model": "JMicron Generic USB Device",
         "PNPDeviceID": "USBSTOR\\DISK&VEN_JMICRON&PROD_GENERIC&REV_0508\\DD5641988394B&0"},
    ],
    "parts": [
        {"DiskNumber": 0, "DriveLetter": "D", "Size": 500000000000, "AccessPaths": ["D:\\", "\\\\?\\Volume{d0}\\"]},
        {"DiskNumber": 1, "DriveLetter": "E", "Size": 1000000000000, "AccessPaths": ["E:\\", "\\\\?\\Volume{e1}\\"]},
        {"DiskNumber": 2, "DriveLetter": "F", "Size": 250000000000, "AccessPaths": ["F:\\", "\\\\?\\Volume{f2}\\"]},
        {"DiskNumber": 3, "DriveLetter": "G", "Size": 32000000000, "AccessPaths": ["G:\\", "\\\\?\\Volume{g3}\\"]},
        {"DiskNumber": 4, "DriveLetter": "H", "Size": 63800000000, "AccessPaths": ["H:\\", "\\\\?\\Volume{h4}\\"]},
        {"DiskNumber": 6, "DriveLetter": "C", "Size": 999000000000, "AccessPaths": ["C:\\", "\\\\?\\Volume{c6}\\"]},
    ],
    "vols": [
        {"Path": "\\\\?\\Volume{d0}\\", "DriveLetter": "D", "FileSystemLabel": "Games", "FileSystem": "NTFS", "Size": 500000000000, "SizeRemaining": 188000000000},
        {"Path": "\\\\?\\Volume{e1}\\", "DriveLetter": "E", "FileSystemLabel": "Old backups", "FileSystem": "NTFS", "Size": 1000000000000, "SizeRemaining": 391000000000},
        {"Path": "\\\\?\\Volume{f2}\\", "DriveLetter": "F", "FileSystemLabel": "", "FileSystem": "NTFS", "Size": 250000000000, "SizeRemaining": 212000000000},
        {"Path": "\\\\?\\Volume{g3}\\", "DriveLetter": "G", "FileSystemLabel": "RAVI", "FileSystem": "FAT32", "Size": 32000000000, "SizeRemaining": 9100000000},
        {"Path": "\\\\?\\Volume{h4}\\", "DriveLetter": "H", "FileSystemLabel": "CAMERA", "FileSystem": "exFAT", "Size": 63800000000, "SizeRemaining": 21500000000},
        {"Path": "\\\\?\\Volume{c6}\\", "DriveLetter": "C", "FileSystemLabel": "Windows", "FileSystem": "NTFS", "Size": 999000000000, "SizeRemaining": 512000000000},
    ],
    "page": [{"Name": "C:\\pagefile.sys"}],
    "sysdrive": "C:",
}


def _ensure_demo_file(path: str) -> None:
    """Fill a demo drive with fake 'personal files' so wiping is visible and verifiable."""
    if os.path.exists(path) and os.path.getsize(path) == DEMO_BACKING:
        return          # keep whatever a demo erase did to it; reset_demo() starts afresh
    os.makedirs(DEMO_DIR, exist_ok=True)
    chunk = (b"PHOTO_2024_beach.jpg|whatsapp backup|bank statement.pdf|" * 20000)[: 1024 * 1024]
    blank_ff, blank_00 = b"\xff" * len(chunk), bytes(len(chunk))
    with open(path, "wb") as f:   # like a real drive: files, deleted files, and never-used space
        for i in range(DEMO_BACKING // len(chunk)):
            f.write(chunk if i % 5 in (0, 1) else blank_ff if i % 5 == 2 else blank_00)


def reset_demo() -> None:
    """Fresh demo drives full of fake files, once per launch of the demo."""
    import glob
    for f in glob.glob(os.path.join(DEMO_DIR, "demo-*.img")):
        try:
            os.remove(f)
        except OSError:
            pass


def demo_devices() -> list[dict]:
    out = []
    # The demo drives are made up: where Nil happens to sit on this PC says nothing about them.
    for d in windows_from_raw(_DEMO_RAW, guard_self=False):
        path = os.path.join(DEMO_DIR, f"demo-{d['number']}.img")
        _ensure_demo_file(path)
        d.update(display_size=d["size"], size=DEMO_BACKING, path=path, demo=True)
        out.append(d)
    return out


# --------------------------------------------------------------------------- Public

def list_devices(demo: bool) -> list[dict]:
    if demo:
        return demo_devices()
    if SYSTEM == "Windows":
        return _windows_devices()
    if SYSTEM == "Darwin":
        from . import macdisk
        return macdisk.devices()
    if SYSTEM == "Linux":
        return _linux_devices()
    raise RuntimeError(f"Drive wiping is not supported on {SYSTEM} yet")


def find(device_id: str, demo: bool) -> dict | None:
    """Fresh lookup straight before a wipe, so a re-plugged device can never be confused with another."""
    return next((d for d in list_devices(demo) if d["id"] == device_id), None)
