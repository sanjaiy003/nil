"""Partitions: see a drive's layout and create, format, shrink, extend, delete, rename and re-letter
partitions, separately from erasing.

Every backend returns the same layout:
    {"style": "GPT"|"MBR"|"RAW", "size": bytes, "segments": [ ...in disk order... ]}
where a segment is either a partition
    {"kind": "part", "number", "offset", "size", "letter", "label", "fs", "used", "type",
     "min_size", "max_size", "can": {action: True | "reason it can't"}, "confirm": text to type}
or free space
    {"kind": "free", "offset", "size", "can": {"create": True}}

Safety: on the disk Windows runs from, partitions Windows needs (system, boot, EFI, recovery,
reserved, page file, Nil's own) can't be deleted or formatted. Delete and format always need the
partition's letter (or DELETE / FORMAT) typed to confirm.
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import time

SYSTEM = platform.system()
MB = 1024 * 1024
MIN_GAP = 8 * MB
FILESYSTEMS = ("exFAT", "NTFS", "FAT32")
SPECIAL_TYPES = ("System", "Reserved", "Recovery", "Unknown")


class DiskError(RuntimeError):
    pass


def _clean_label(label: str, fs: str) -> str:
    keep = "".join(c for c in (label or "") if c.isalnum() or c in " -_")
    return (keep.upper()[:11] if fs == "FAT32" else keep[:32]).strip() or ("USB" if fs != "NTFS" else "DATA")


def _segments(parts: list[dict], size: int, start: int = MB, tail: int = MB) -> list[dict]:
    """Partitions in disk order with the unallocated gaps between them."""
    out, pos = [], start
    for p in sorted(parts, key=lambda p: p["offset"]):
        if p["offset"] - pos >= MIN_GAP:
            out.append({"kind": "free", "offset": pos, "size": p["offset"] - pos})
        out.append(p)
        pos = max(pos, p["offset"] + p["size"])
    if size - tail - pos >= MIN_GAP:
        out.append({"kind": "free", "offset": pos, "size": size - tail - pos})
    return out


def decorate(layout: dict, device: dict, guard_letters: dict | None = None) -> dict:
    """Work out what each segment allows, and what must be typed to confirm."""
    guard_letters = guard_letters or {}
    on_system_disk = bool(device.get("protected"))
    segs = layout["segments"]
    for i, s in enumerate(segs):
        if s["kind"] == "free":
            s["can"] = {"create": True if layout["style"] != "RAW" or not on_system_disk else "The disk isn't set up"}
            continue
        letter = (s.get("letter") or "").upper()
        why_not = ""
        if on_system_disk and (s.get("type") in SPECIAL_TYPES or s.get("is_system") or s.get("is_boot")):
            why_not = "Windows needs this partition" if SYSTEM == "Windows" or device.get("demo") else "The system needs this partition"
        elif letter and letter in guard_letters:
            why_not = guard_letters[letter]
        nxt = segs[i + 1] if i + 1 < len(segs) else None
        can_shrink = bool(s.get("fs")) and s.get("min_size") is not None and s["min_size"] < s["size"] - MIN_GAP
        can_extend = nxt is not None and nxt["kind"] == "free" and bool(s.get("fs"))
        s["can"] = {
            "format": why_not or True,
            "delete": why_not or True,
            "shrink": True if can_shrink else ("Nothing can be freed" if s.get("fs") else "Format it first"),
            "extend": True if can_extend else "There's no free space right after it",
            "letter": why_not or (True if SYSTEM == "Windows" or device.get("demo") else "Not available here"),
            "label": True if s.get("fs") else "Format it first",
        }
        if SYSTEM != "Windows" and not device.get("demo"):
            os_name = "a Mac" if SYSTEM == "Darwin" else "Linux"
            s["can"]["shrink"] = s["can"]["extend"] = f"Not available on {os_name} yet"
            s["can"]["letter"] = "Drive letters are a Windows thing"
            if SYSTEM == "Darwin" and s.get("mount") == "/":
                s["can"]["format"] = s["can"]["delete"] = "macOS is running from it"
        if can_extend and s.get("max_size") is None:
            s["max_size"] = s["size"] + nxt["size"]
        s["confirm"] = letter or "DELETE"
    layout["can_initialize"] = layout["style"] == "RAW" and not on_system_disk
    return layout


# --------------------------------------------------------------------------- Windows

_PS_LAYOUT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$n = __N__
$d = Get-Disk -Number $n
$parts = @()
foreach ($p in (Get-Partition -DiskNumber $n)) {
  $v = $p | Get-Volume
  $min = $null; $max = $null
  if ($v -and $v.FileSystem) { $s = Get-PartitionSupportedSize -DiskNumber $n -PartitionNumber $p.PartitionNumber; $min = $s.SizeMin; $max = $s.SizeMax }
  $parts += @{number=$p.PartitionNumber; offset=$p.Offset; size=$p.Size; type=[string]$p.Type; letter=[string]$p.DriveLetter;
              is_system=$p.IsSystem; is_boot=$p.IsBoot; fs=[string]$v.FileSystem; label=[string]$v.FileSystemLabel;
              free=$v.SizeRemaining; min_size=$min; max_size=$max}
}
@{style=[string]$d.PartitionStyle; size=$d.Size; parts=@($parts)} | ConvertTo-Json -Depth 4 -Compress
"""


def _ps(script: str, timeout: int = 900) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                       timeout=timeout, creationflags=0x08000000)
    if r.returncode != 0 or (r.stderr or "").strip():
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        msg = next((m for m in msg if m.strip() and not m.strip().startswith(("At line", "+", "CategoryInfo",
                                                                               "FullyQualifiedErrorId"))), "")
        if r.returncode != 0 or msg:
            raise DiskError(msg or "Windows refused the change")
    return r.stdout


def _windows_layout(device: dict) -> dict:
    raw = json.loads(_ps(_PS_LAYOUT.replace("__N__", str(int(device["number"])))) or "{}")
    parts = []
    for p in raw.get("parts") or []:
        if isinstance(p, dict):
            letter = (p.get("letter") or "").strip("\x00 ")
            fs = p.get("fs") or ""
            parts.append({"kind": "part", "number": int(p["number"]), "offset": int(p["offset"]), "size": int(p["size"]),
                          "type": p.get("type") or "", "letter": letter if letter.isalpha() else "",
                          "is_system": bool(p.get("is_system")), "is_boot": bool(p.get("is_boot")),
                          "fs": fs, "label": p.get("label") or "",
                          "used": (int(p["size"]) - int(p["free"])) if fs and p.get("free") is not None else None,
                          "min_size": int(p["min_size"]) if p.get("min_size") else None,
                          "max_size": int(p["max_size"]) if p.get("max_size") else None})
    style = (raw.get("style") or "RAW").upper()
    size = int(raw.get("size") or device.get("size") or 0)
    return {"style": style, "size": size, "segments": _segments(parts, size) if style != "RAW" else
            [{"kind": "free", "offset": 0, "size": size}]}


def _windows_action(device: dict, action: str, a: dict) -> str:
    n = int(device["number"])
    sel = f"-DiskNumber {n} -PartitionNumber {int(a.get('number', 0))}"
    if action == "initialize":
        style = a.get("style", "GPT")
        if style not in ("GPT", "MBR"):
            raise DiskError("Choose GPT or MBR.")
        _ps(f"Initialize-Disk -Number {n} -PartitionStyle {style}")
        return f"Set up the disk ({style})."
    if action == "create":
        fs = a.get("fs", "exFAT")
        label = _clean_label(a.get("label", ""), fs)
        if fs not in FILESYSTEMS:
            raise DiskError("Unknown file system")
        style = "GPT" if (device.get("display_size") or device["size"]) > 2 * 10**12 else "MBR"
        size, offset = int(a["size"]), int(a["offset"])
        for attempt in range(3):     # a full-size request may need trimming by the partition table's own needs
            try:
                _ps(f"$ErrorActionPreference='Stop'; Set-Disk -Number {n} -IsOffline $false -ErrorAction SilentlyContinue; "
                    f"if ((Get-Disk -Number {n}).PartitionStyle -eq 'RAW') {{ Initialize-Disk -Number {n} -PartitionStyle {style} }}; "
                    f"New-Partition -DiskNumber {n} -Offset {offset} -Size {size} -AssignDriveLetter | "
                    f"Format-Volume -FileSystem {fs} -NewFileSystemLabel '{label}' -Confirm:$false | Out-Null")
                break
            except DiskError:
                if not a.get("_full") or attempt == 2:
                    raise
                size -= 16 * MB
        return f"Created a new {fs} partition named {label}."
    if action == "format":
        fs = a.get("fs", "exFAT")
        if fs not in FILESYSTEMS:
            raise DiskError("Unknown file system")
        label = _clean_label(a.get("label", ""), fs)
        _ps(f"$ErrorActionPreference='Stop'; Get-Partition {sel} | Format-Volume -FileSystem {fs} "
            f"-NewFileSystemLabel '{label}' -Confirm:$false -Force | Out-Null")
        return f"Formatted as {fs} named {label}."
    if action == "delete":
        _ps(f"$ErrorActionPreference='Stop'; Remove-Partition {sel} -Confirm:$false")
        return "Deleted the partition. Its space is now unallocated."
    if action in ("shrink", "extend"):
        _ps(f"$ErrorActionPreference='Stop'; Resize-Partition {sel} -Size {int(a['size'])}")
        return ("Shrunk" if action == "shrink" else "Extended") + " the partition."
    if action == "letter":
        letter = (a.get("letter") or "").upper()[:1]
        if letter and not re.fullmatch(r"[D-Z]", letter):
            raise DiskError("Pick a letter from D to Z.")
        if letter:
            _ps(f"$ErrorActionPreference='Stop'; Set-Partition {sel} -NewDriveLetter {letter}")
            return f"Drive letter changed to {letter}:."
        _ps(f"$ErrorActionPreference='Stop'; $p = Get-Partition {sel}; "
            f"if ($p.DriveLetter) {{ Remove-PartitionAccessPath {sel} -AccessPath ($p.DriveLetter + ':\\') }}")
        return "Drive letter removed."
    if action == "label":
        _ps(f"$ErrorActionPreference='Stop'; Get-Partition {sel} | Set-Volume -NewFileSystemLabel '{_clean_label(a.get('label', ''), 'NTFS')}'")
        return "Renamed."
    raise DiskError("Unknown action")


# --------------------------------------------------------------------------- Linux (Nil Boot)

def _run(cmd: list[str], timeout: int = 600) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise DiskError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "failed")
    return r.stdout


def parse_parted(text: str) -> tuple[str, int, list[dict]]:
    """`parted -sm DEV unit B print free` -> (style, size, partitions)."""
    style, size, parts = "RAW", 0, []
    for line in text.splitlines():
        f = line.rstrip(";").split(":")
        if len(f) >= 6 and f[0].startswith("/dev/"):
            size, style = int(f[1].rstrip("B")), {"gpt": "GPT", "msdos": "MBR"}.get(f[5], "RAW")
        elif len(f) >= 5 and f[0].isdigit():
            parts.append({"kind": "part", "number": int(f[0]), "offset": int(f[1].rstrip("B")),
                          "size": int(f[3].rstrip("B")), "fs": {"ntfs": "NTFS", "fat32": "FAT32", "fat16": "FAT"}.get(f[4], f[4]),
                          "type": "", "letter": "", "label": "", "used": None, "min_size": None, "max_size": None})
    return style, size, parts


def _part_path(dev: str, number: int) -> str:
    return f"{dev}{'p' if dev[-1].isdigit() else ''}{number}"


def _linux_layout(device: dict) -> dict:
    style, size, parts = parse_parted(_run(["parted", "-sm", device["path"], "unit", "B", "print", "free"]))
    for p in parts:
        try:
            info = json.loads(_run(["lsblk", "-J", "-b", "-o", "FSTYPE,LABEL,FSUSED", _part_path(device["path"], p["number"])]))
            b = info["blockdevices"][0]
            p["label"] = b.get("label") or ""
            p["fs"] = {"exfat": "exFAT", "vfat": "FAT32", "ntfs": "NTFS"}.get(b.get("fstype") or "", p["fs"])
            p["used"] = int(b["fsused"]) if b.get("fsused") else None
        except Exception:
            pass
    size = size or device["size"]
    return {"style": style, "size": size, "segments": _segments(parts, size) if style != "RAW" else
            [{"kind": "free", "offset": 0, "size": size}]}


def _mkfs(path: str, fs: str, label: str) -> None:
    if fs == "exFAT":
        _run(["mkfs.exfat", "-L", label, path])
    elif fs == "FAT32":
        _run(["mkfs.vfat", "-F", "32", "-n", label, path])
    else:
        _run(["mkfs.ntfs", "-Q", "-L", label, path])


def _linux_action(device: dict, action: str, a: dict) -> str:
    dev = device["path"]
    if action == "initialize":
        _run(["parted", "-s", dev, "mklabel", "gpt" if a.get("style", "GPT") == "GPT" else "msdos"])
        return "Set up the disk."
    if action == "create":
        fs = a.get("fs", "exFAT")
        label = _clean_label(a.get("label", ""), fs)
        if parse_parted(_run(["parted", "-sm", dev, "unit", "B", "print"]))[0] == "RAW":
            _run(["parted", "-s", dev, "mklabel", "msdos" if device["size"] < 2 * 10**12 else "gpt"])
        before = {p["number"] for p in parse_parted(_run(["parted", "-sm", dev, "unit", "B", "print"]))[2]}
        start = int(a.get("offset") or MB)
        end = start + int(a["size"]) - 1 if a.get("size") else int(a.get("gap_end", 0)) or "100%"
        _run(["parted", "-s", "-a", "optimal", dev, "unit", "B", "mkpart", "primary", str(start), str(end)])
        _run(["partprobe", dev])
        time.sleep(1)
        new = [p for p in parse_parted(_run(["parted", "-sm", dev, "unit", "B", "print"]))[2] if p["number"] not in before]
        if not new:
            raise DiskError("The new partition didn't appear")
        _mkfs(_part_path(dev, new[0]["number"]), fs, label)
        return f"Created a new {fs} partition named {label}."
    if action == "format":
        fs = a.get("fs", "exFAT")
        label = _clean_label(a.get("label", ""), fs)
        _mkfs(_part_path(dev, int(a["number"])), fs, label)
        return f"Formatted as {fs} named {label}."
    if action == "delete":
        _run(["parted", "-s", dev, "rm", str(int(a["number"]))])
        return "Deleted the partition."
    if action == "label":
        part = _part_path(dev, int(a["number"]))
        fs = json.loads(_run(["lsblk", "-J", "-o", "FSTYPE", part]))["blockdevices"][0].get("fstype") or ""
        label = _clean_label(a.get("label", ""), "FAT32" if fs == "vfat" else "NTFS")
        tool = {"exfat": ["exfatlabel", part, label], "vfat": ["fatlabel", part, label], "ntfs": ["ntfslabel", part, label],
                "ext4": ["e2label", part, label]}.get(fs)
        if not tool:
            raise DiskError("Nil can't rename this kind of partition.")
        _run(tool)
        return "Renamed."
    raise DiskError("On the boot pen drive, Nil can create, format and delete partitions. "
                    "Use the Windows app to shrink, extend, rename or change letters.")


# --------------------------------------------------------------------------- demo

class DemoDisks:
    """A believable partition table per demo drive, changed by the same actions."""

    def __init__(self):
        self.tables: dict[str, dict] = {}

    def layout(self, device: dict) -> dict:
        if device["id"] not in self.tables:
            size = device.get("display_size") or device["size"]
            parts = []
            if device.get("protected"):
                parts = [{"number": 1, "offset": MB, "size": 100 * MB, "type": "System", "fs": "FAT32", "label": "EFI",
                          "letter": "", "is_system": True, "used": 33 * MB},
                         {"number": 2, "offset": 101 * MB, "size": 16 * MB, "type": "Reserved", "fs": "", "label": "",
                          "letter": "", "used": None},
                         {"number": 3, "offset": 117 * MB, "size": size - 117 * MB - 800 * MB, "type": "Basic",
                          "fs": "NTFS", "label": "Windows", "letter": "C", "is_boot": True, "used": 487 * 10**9},
                         {"number": 4, "offset": size - 799 * MB, "size": 750 * MB, "type": "Recovery", "fs": "NTFS",
                          "label": "", "letter": "", "used": 520 * MB}]
            else:
                for i, v in enumerate(device.get("volumes") or []):
                    parts.append({"number": i + 1, "offset": MB, "size": size - 2 * MB, "type": "Basic", "fs": v.get("fs"),
                                  "label": v.get("label"), "letter": v.get("letter"), "used": v.get("used")})
            for p in parts:
                p.update(kind="part", min_size=(p["used"] or 0) + 64 * MB if p.get("fs") else None, max_size=None)
                p.setdefault("is_system", False)
                p.setdefault("is_boot", False)
            self.tables[device["id"]] = {"style": "GPT" if parts else "RAW", "size": size, "parts": parts}
        t = self.tables[device["id"]]
        segs = _segments([dict(p) for p in t["parts"]], t["size"]) if t["style"] != "RAW" else \
            [{"kind": "free", "offset": 0, "size": t["size"]}]
        return {"style": t["style"], "size": t["size"], "segments": segs}

    def action(self, device: dict, action: str, a: dict) -> str:
        self.layout(device)
        t = self.tables[device["id"]]
        time.sleep(0.6)
        part = next((p for p in t["parts"] if p["number"] == int(a.get("number", -1))), None)
        if action == "initialize":
            t["style"] = a.get("style", "GPT")
            return f"Set up the disk ({t['style']})."
        if action == "create":
            if t["style"] == "RAW":
                t["style"] = "MBR"
            gap = next(s for s in _segments([dict(p) for p in t["parts"]], t["size"])
                       if s["kind"] == "free" and s["offset"] <= int(a.get("offset") or MB) < s["offset"] + s["size"])
            size = min(int(a.get("size") or gap["size"]), gap["size"])
            fs = a.get("fs", "exFAT")
            used_letters = {p["letter"] for p in t["parts"]}
            letter = next(l for l in "EFGHIJKLMNOPQRSTUVWXYZ" if l not in used_letters)
            t["parts"].append({"kind": "part", "number": max([p["number"] for p in t["parts"]] + [0]) + 1,
                               "offset": gap["offset"], "size": size, "type": "Basic", "fs": fs,
                               "label": _clean_label(a.get("label", ""), fs), "letter": letter, "used": 0,
                               "is_system": False, "is_boot": False, "min_size": 64 * MB, "max_size": None})
            return f"Created a new {fs} partition named {_clean_label(a.get('label', ''), fs)}."
        if not part:
            raise DiskError("That partition is gone. Refresh and try again.")
        if action == "format":
            part.update(fs=a.get("fs", "exFAT"), label=_clean_label(a.get("label", ""), a.get("fs", "exFAT")), used=0,
                        min_size=64 * MB)
            return f"Formatted as {part['fs']} named {part['label']}."
        if action == "delete":
            t["parts"].remove(part)
            return "Deleted the partition. Its space is now unallocated."
        if action in ("shrink", "extend"):
            part["size"] = int(a["size"])
            return ("Shrunk" if action == "shrink" else "Extended") + " the partition."
        if action == "letter":
            part["letter"] = (a.get("letter") or "").upper()[:1]
            return f"Drive letter changed to {part['letter']}:." if part["letter"] else "Drive letter removed."
        if action == "label":
            part["label"] = _clean_label(a.get("label", ""), part.get("fs") or "NTFS")
            return "Renamed."
        raise DiskError("Unknown action")

    def volumes(self, device_id: str) -> list[dict] | None:
        t = self.tables.get(device_id)
        if not t:
            return None
        return [{"letter": p["letter"], "label": p["label"], "fs": p["fs"], "size": p["size"], "used": p["used"]}
                for p in t["parts"] if p.get("fs") and p.get("type") not in SPECIAL_TYPES]


# --------------------------------------------------------------------------- public

def _mac_layout(device: dict) -> dict:
    from . import macdisk
    raw = macdisk.layout(device)
    parts = [dict(p, kind="part") for p in raw["parts"]]
    size = raw["size"] or device["size"]
    return {"style": raw["style"], "size": size, "segments": _segments(parts, size) if raw["style"] != "RAW" else
            [{"kind": "free", "offset": 0, "size": size}]}


def _mac_action(device: dict, action: str, a: dict) -> str:
    from . import macdisk
    if action == "initialize":
        raise DiskError("On a Mac, create a partition and Nil sets the disk up at the same time.")
    segs = _mac_layout(device)["segments"]
    if action == "create":
        before = [s for s in segs if s["kind"] == "part" and s["offset"] < int(a.get("offset") or 0)]
        part_id = before[-1]["id"] if before else None
        a = dict(a, label=_clean_label(a.get("label", ""), a.get("fs", "exFAT")))
    else:
        seg = next((s for s in segs if s["kind"] == "part" and s["number"] == int(a.get("number", -1))), None)
        if not seg:
            raise DiskError("That partition is gone. Refresh and try again.")
        part_id = seg["id"]
        a = dict(a, label=_clean_label(a.get("label", ""), a.get("fs", "exFAT")))
    try:
        return macdisk.act(device, action, a, part_id)
    except (ValueError, RuntimeError) as e:
        raise DiskError(str(e))


def layout(device: dict, demo: "DemoDisks | None") -> dict:
    if device.get("demo"):
        return demo.layout(device)
    if SYSTEM == "Windows":
        return _windows_layout(device)
    return _mac_layout(device) if SYSTEM == "Darwin" else _linux_layout(device)


def act(device: dict, action: str, args: dict, demo: "DemoDisks | None") -> str:
    if device.get("demo"):
        return demo.action(device, action, args)
    if SYSTEM == "Windows":
        return _windows_action(device, action, args)
    return _mac_action(device, action, args) if SYSTEM == "Darwin" else _linux_action(device, action, args)


def validate(layout_: dict, action: str, args: dict, typed: str) -> dict:
    """Check an action against the decorated layout. Returns the segment it applies to."""
    segs = layout_["segments"]
    if action == "initialize":
        if not layout_.get("can_initialize"):
            raise DiskError("This disk is already set up.")
        if args.get("style", "GPT") not in ("GPT", "MBR"):
            raise DiskError("Choose GPT or MBR.")
        return {}
    if action == "create":
        off = int(args.get("offset") or 0)
        seg = next((s for s in segs if s["kind"] == "free" and s["offset"] <= off < s["offset"] + s["size"]), None)
        if not seg:
            raise DiskError("Pick an unallocated area first.")
        if seg["can"]["create"] is not True:
            raise DiskError(seg["can"]["create"])
        if args.get("size") and int(args["size"]) > seg["size"]:
            raise DiskError("That's bigger than the free space.")
        if args.get("size") and int(args["size"]) < 16 * MB:
            raise DiskError("A partition needs at least 16 MB.")
        if args.get("fs", "exFAT") not in FILESYSTEMS:
            raise DiskError("Unknown file system")
        if args.get("fs") == "FAT32" and (args.get("size") or seg["size"]) > 32 * 10**9 and SYSTEM == "Windows":
            raise DiskError("Windows can only make FAT32 partitions up to 32 GB. Choose exFAT, or a smaller size.")
        # Always say exactly where: "use the maximum size" lets Windows pick the biggest gap, not the chosen one.
        start = -(-seg["offset"] // MB) * MB
        end = seg["offset"] + seg["size"]
        args["offset"] = max(start, off - off % MB) if args.get("size") else start
        if not args.get("size") or args["offset"] + int(args["size"]) > end:
            args["size"] = (end - args["offset"]) // MB * MB
            args["_full"] = True
        return seg
    seg = next((s for s in segs if s["kind"] == "part" and s["number"] == int(args.get("number", -1))), None)
    if not seg:
        raise DiskError("That partition is gone. Refresh and try again.")
    allowed = seg["can"].get(action)
    if allowed is not True:
        raise DiskError(allowed or "Not possible for this partition.")
    if action in ("delete", "format") and (typed or "").strip().upper() != seg["confirm"]:
        raise DiskError(f"Type {seg['confirm']} to confirm.")
    if action == "shrink":
        new = int(args.get("size", 0))
        if not (seg["min_size"] <= new < seg["size"]):
            raise DiskError(f"Choose a size between {seg['min_size'] // MB:,} MB and {seg['size'] // MB:,} MB.")
    if action == "extend":
        new = int(args.get("size", 0))
        if not (seg["size"] < new <= (seg.get("max_size") or seg["size"])):
            raise DiskError("Choose a size up to the end of the free space after it.")
    if action == "letter" and args.get("letter") and not re.fullmatch(r"[D-Zd-z]", args["letter"]):
        raise DiskError("Pick a letter from D to Z.")
    if action == "format" and args.get("fs", "exFAT") not in FILESYSTEMS:
        raise DiskError("Unknown file system")
    return seg
