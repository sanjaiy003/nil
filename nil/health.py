"""Drive health from S.M.A.R.T. (via smartctl, bundled in tools/ or installed on Nil Boot).

What matters for erasing:
  * reallocated sectors: the drive moved failing sectors to spares. The old copies can't be
    overwritten by any software, so a hard drive with any of them can't get a Verified overwrite.
  * pending / uncorrectable sectors and a failed self-assessment: the drive is dying and a long
    overwrite may fail part-way.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys

SYSTEM = platform.system()


def _smartctl() -> str | None:
    from . import tools
    return tools.find("smartctl")


def _attr(table: list, ident: int) -> int | None:
    for a in table or []:
        if a.get("id") == ident:
            raw = a.get("raw", {})
            v = raw.get("value")
            return int(v) if isinstance(v, (int, float)) else None
    return None


def parse(data: dict) -> dict:
    """smartctl -j output -> what Nil shows. Pure, so it's tested."""
    h = {"available": True, "passed": None, "reallocated": None, "pending": None, "uncorrectable": None,
         "power_on_hours": None, "percent_used": None, "media_errors": None, "temperature": None, "warnings": []}
    if "smart_status" in data:
        h["passed"] = bool(data["smart_status"].get("passed"))
    h["power_on_hours"] = (data.get("power_on_time") or {}).get("hours")
    h["temperature"] = (data.get("temperature") or {}).get("current")
    table = (data.get("ata_smart_attributes") or {}).get("table")
    if table:
        h["reallocated"] = _attr(table, 5)
        h["pending"] = _attr(table, 197)
        h["uncorrectable"] = _attr(table, 198)
    nv = data.get("nvme_smart_health_information_log")
    if nv:
        h["percent_used"] = nv.get("percentage_used")
        h["media_errors"] = nv.get("media_errors")
    w = h["warnings"]
    if h["passed"] is False:
        w.append("The drive reports that it is failing. Erasing may stop part-way; physical destruction is safer.")
    if h["reallocated"]:
        w.append(f"{h['reallocated']:,} sectors were moved to spares by the drive. Their old contents can't be "
                 "overwritten by any software, so this can't be a Verified overwrite.")
    if h["pending"] or h["uncorrectable"]:
        w.append("Some sectors can't be read reliably. The wipe may report errors on them.")
    if h["media_errors"]:
        w.append(f"The drive has logged {h['media_errors']:,} media errors.")
    if h["percent_used"] is not None and h["percent_used"] >= 90:
        w.append(f"This SSD has used {h['percent_used']}% of its rated life.")
    return h


def read(device: dict) -> dict:
    if device.get("demo"):
        return demo(device)
    exe = _smartctl()
    if not exe:
        return {"available": False, "reason": "The health check isn't available in this copy of Nil yet. It arrives with Nil's next update.", "warnings": []}
    target = f"/dev/pd{device['number']}" if SYSTEM == "Windows" else device.get("node") or device["path"]
    flags = 0x08000000 if SYSTEM == "Windows" else 0
    for extra in ([], ["-d", "sat"]):
        try:
            r = subprocess.run([exe, "-j", "-a", *extra, target], capture_output=True, text=True, timeout=30,
                               creationflags=flags)
            data = json.loads(r.stdout or "{}")
        except Exception:
            continue
        if data.get("smart_status") or data.get("ata_smart_attributes") or data.get("nvme_smart_health_information_log"):
            return parse(data)
    return {"available": False, "reason": "This drive (or its USB adapter) doesn't share health data.", "warnings": []}


def demo(device: dict) -> dict:
    kind = device.get("kind") or device.get("detected_kind")
    if device["bus"] == "USB" or kind in ("usb", "sd") or not kind:
        return {"available": False, "reason": "This drive (or its USB adapter) doesn't share health data.", "warnings": []}
    if kind == "nvme":
        return parse({"smart_status": {"passed": True}, "power_on_time": {"hours": 6120}, "temperature": {"current": 38},
                      "nvme_smart_health_information_log": {"percentage_used": 4, "media_errors": 0}})
    if kind == "hdd":
        return parse({"smart_status": {"passed": True}, "power_on_time": {"hours": 21877}, "temperature": {"current": 34},
                      "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 0}}, {"id": 197, "raw": {"value": 0}},
                                                         {"id": 198, "raw": {"value": 0}}]}})
    return parse({"smart_status": {"passed": True}, "power_on_time": {"hours": 9310}, "temperature": {"current": 31},
                  "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 0}}]}})
