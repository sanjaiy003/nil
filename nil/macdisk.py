"""macOS: finding drives, getting them ready, formatting and partitions, using Apple's own `diskutil`.

What's different from Windows and Linux:
  * Raw access goes through /dev/rdiskN (the unbuffered "raw" device: much faster than /dev/diskN).
  * macOS can't send ATA Secure Erase or NVMe Sanitize to a drive, so Mac erases are overwrites, graded
    honestly. A Mac's own internal SSD is never offered: macOS keeps it encrypted, and Apple's
    "Erase All Content and Settings" destroys that key, which is the right way to erase a Mac.
  * Serial numbers come from System Information (system_profiler), matched by disk name.
"""
from __future__ import annotations

import json
import plistlib
import re
import subprocess

from . import detect


def _run(cmd: list[str], timeout: int = 60) -> bytes:
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).decode(errors="replace").strip().splitlines()[-1:] or ["diskutil failed"])
    return r.stdout


def _plist(cmd: list[str]) -> dict:
    return plistlib.loads(_run(cmd))


# --------------------------------------------------------------------------- serial numbers
def serials_from_profiler(data: dict) -> dict[str, dict]:
    """system_profiler -json SPUSBDataType SPSerialATADataType SPNVMeDataType SPCardReaderDataType
    -> {"disk4": {"serial": ..., "model": ..., "revision": ...}}"""
    out: dict[str, dict] = {}

    def walk(node, parent):
        if isinstance(node, dict):
            here = {"serial": (node.get("serial_num") or node.get("device_serial") or node.get("spsata_serial_number")
                               or node.get("spnvme_serial-number") or "").strip(),
                    "model": (node.get("device_model") or node.get("_name") or "").strip(),
                    "revision": (node.get("device_revision") or node.get("spsata_revision") or "").strip()}
            info = {k: here[k] or parent.get(k, "") for k in here}      # a disk's "Media" entry inherits its device's serial
            bsd = node.get("bsd_name")
            if bsd and re.fullmatch(r"disk\d+", bsd):
                old = out.get(bsd, {})
                out[bsd] = {k: old.get(k) or info[k] for k in info}
            for v in node.values():
                walk(v, info)
        elif isinstance(node, list):
            for v in node:
                walk(v, parent)

    walk(data, {})
    return out


def _serials() -> dict[str, dict]:
    try:
        return serials_from_profiler(json.loads(_run(["system_profiler", "-json", "SPUSBDataType", "SPSerialATADataType",
                                                      "SPNVMeDataType", "SPCardReaderDataType"], timeout=60)))
    except Exception:
        return {}


# --------------------------------------------------------------------------- devices
BUS = {"USB": "USB", "SATA": "SATA", "PCI-Express": "NVME", "PCI": "NVME", "NVMe": "NVME", "Apple Fabric": "NVME",
       "Secure Digital": "SD", "Thunderbolt": "THUNDERBOLT", "FireWire": "FIREWIRE", "SAS": "SAS"}


def from_raw(listing: dict, infos: dict[str, dict], serials: dict[str, dict], system_disks: set[str]) -> list[dict]:
    """listing: `diskutil list -plist physical`; infos: {"disk2": `diskutil info -plist disk2`, ...}."""
    from .devices import stable_id
    devices = []
    parts_of = {d["DeviceIdentifier"]: d.get("Partitions", []) for d in listing.get("AllDisksAndPartitions", [])}
    for name in listing.get("WholeDisks", []):
        info = infos.get(name) or {}
        if info.get("VirtualOrPhysical") == "Virtual" or info.get("BusProtocol") == "Disk Image":
            continue
        bus = BUS.get(info.get("BusProtocol", ""), (info.get("BusProtocol") or "").upper())
        size = int(info.get("TotalSize") or info.get("Size") or 0)
        prof = serials.get(name, {})
        model = (prof.get("model") or info.get("MediaName") or info.get("IORegistryEntryName") or name).strip()
        ssd = bool(info.get("SolidState"))
        media = "SSD" if ssd else ("HDD" if bus in ("SATA", "SAS") else "")
        c = detect.classify(bus, media, 0 if ssd else (7200 if bus in ("SATA", "SAS") else None), size, model)
        vols = []
        for p in parts_of.get(name, []):
            if p.get("Content") in ("EFI", "Apple_Boot", "Microsoft Reserved"):
                continue
            vols.append({"letter": "", "label": p.get("VolumeName") or "", "fs": _fs_name(p.get("Content", "")),
                         "size": int(p.get("Size") or 0), "used": None, "mount": p.get("MountPoint") or ""})
        protected = ""
        if name in system_disks:
            protected = "macOS is running from it"
        elif info.get("Internal") and bus == "NVME" and "APPLE" in model.upper():
            protected = ("This Mac's own drive. To erase this Mac, use Erase All Content and Settings "
                         "(System Settings › General › Transfer or Reset)")
        serial = prof.get("serial", "")
        devices.append({
            "id": stable_id(serial, model, size, name), "name": detect.name_with_real_capacity(detect.friendly_name(model), size),
            "model": model, "serial": serial, "firmware": prof.get("revision", ""), "size": size, "bus": bus or "UNKNOWN",
            "kind": c["kind"], "detected_kind": c["kind"], "confidence": c["confidence"], "evidence": c["evidence"],
            "volumes": vols, "offline": False, "path": f"/dev/r{name}", "node": f"/dev/{name}", "number": name,
            "protected": protected, "is_system": bool(protected),
            "removable": bool(info.get("Removable") or info.get("RemovableMedia") or info.get("Ejectable")) or bus in ("USB", "SD"),
            "demo": False,
        })
    return devices


def _fs_name(content: str) -> str:
    c = content.lower()
    return {"microsoft basic data": "exFAT/FAT", "windows_fat_32": "FAT32", "windows_ntfs": "NTFS", "apple_apfs": "APFS",
            "apple_hfs": "Mac OS Extended", "exfat": "exFAT", "dos_fat_32": "FAT32"}.get(c, content)


def system_disks() -> set[str]:
    """Physical disks holding the running macOS (APFS volumes live on a 'physical store' partition)."""
    out = set()
    try:
        info = _plist(["diskutil", "info", "-plist", "/"])
        stores = info.get("APFSPhysicalStores") or []
        for s in stores:
            m = re.match(r"(disk\d+)", s.get("APFSPhysicalStore", ""))
            if m:
                out.add(m.group(1))
        m = re.match(r"(disk\d+)", info.get("ParentWholeDisk", ""))
        if m and not stores:
            out.add(m.group(1))
    except Exception:
        out.add("disk0")
    return out


def devices() -> list[dict]:
    listing = _plist(["diskutil", "list", "-plist", "physical"])
    infos = {}
    for name in listing.get("WholeDisks", []):
        try:
            infos[name] = _plist(["diskutil", "info", "-plist", name])
        except Exception:
            pass
    return from_raw(listing, infos, _serials(), system_disks())


# --------------------------------------------------------------------------- erase preparation
def unmount(device: dict) -> None:
    subprocess.run(["diskutil", "unmountDisk", "force", device["node"]], capture_output=True, timeout=60)


def keep_awake(on: bool, _proc={}) -> None:
    if on and "p" not in _proc:
        import os
        _proc["p"] = subprocess.Popen(["caffeinate", "-dimsu", "-w", str(os.getpid())])
    elif not on and "p" in _proc:
        _proc.pop("p").terminate()


# --------------------------------------------------------------------------- formatting
FS = {"exFAT": "ExFAT", "FAT32": "MS-DOS FAT32", "APFS": "APFS", "Mac OS Extended": "JHFS+"}


def format_disk(device: dict, fs: str, label: str) -> None:
    if fs not in FS:
        raise ValueError("macOS can't create NTFS. Choose exFAT: it works on Windows, Mac, phones and TVs.")
    scheme = "GPT" if fs == "APFS" or (device.get("size") or 0) > 2 * 10**12 else "MBR"
    _run(["diskutil", "eraseDisk", FS[fs], label, scheme, device["node"]], timeout=600)


# --------------------------------------------------------------------------- partitions
def layout(device: dict) -> dict:
    """{style, size, parts[]} from diskutil; parts carry offset/size/fs/label/mount/used/min/max."""
    listing = _plist(["diskutil", "list", "-plist", device["node"]])
    whole = next((d for d in listing.get("AllDisksAndPartitions", []) if d.get("DeviceIdentifier") == device["number"]), {})
    content = whole.get("Content", "")
    style = "GPT" if content == "GUID_partition_scheme" else "MBR" if content == "FDisk_partition_scheme" else "RAW"
    parts = []
    for i, p in enumerate(whole.get("Partitions", []), start=1):
        if p.get("Content") in ("EFI",):
            continue
        try:
            info = _plist(["diskutil", "info", "-plist", p["DeviceIdentifier"]])
        except Exception:
            info = {}
        size = int(p.get("Size") or 0)
        free = int(info.get("FreeSpace") or info.get("APFSContainerFree") or 0)
        parts.append({"number": i, "id": p["DeviceIdentifier"], "offset": int(info.get("PartitionMapPartitionOffset") or 0),
                      "size": size, "fs": _fs_name(p.get("Content", "")), "label": p.get("VolumeName") or "",
                      "letter": "", "mount": p.get("MountPoint") or "", "used": (size - free) if free else None,
                      "type": p.get("Content", ""), "min_size": size, "max_size": size})
    return {"style": style, "size": int(device.get("size") or 0), "parts": parts}


def act(device: dict, action: str, a: dict, part_id: str | None) -> str:
    fs, label = a.get("fs", "exFAT"), a.get("label") or "UNTITLED"
    if action in ("create", "format") and fs not in FS:
        raise ValueError("macOS can't create NTFS. Choose exFAT.")
    if action == "create":
        size = f"{int(a['size']) // 1_000_000}M" if a.get("size") else "0"   # 0 = the rest of the disk
        if not part_id:
            _run(["diskutil", "partitionDisk", device["node"], "1", "GPT" if fs == "APFS" else "MBR", FS[fs], label, "R"], 600)
        else:
            _run(["diskutil", "addPartition", part_id, FS[fs], label, size], 600)
        return f"Created a new {fs} partition named {label}."
    if action == "format":
        _run(["diskutil", "eraseVolume", FS[fs], label, part_id], 600)
        return f"Formatted as {fs} named {label}."
    if action == "delete":
        _run(["diskutil", "eraseVolume", "free", "none", part_id], 300)
        return "Deleted the partition. Its space is now unallocated."
    if action == "label":
        _run(["diskutil", "rename", part_id, label], 60)
        return "Renamed."
    raise ValueError("That isn't available on a Mac yet.")
