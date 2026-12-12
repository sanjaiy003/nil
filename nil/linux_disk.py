"""Low-level drive commands for Linux (Nil Boot). Windows blocks most of these from apps,
which is exactly why the boot pen drive exists.

  NVMe   nvme sanitize (crypto / block erase), falling back to nvme format with crypto erase
  SATA   ATA Secure Erase (enhanced when supported), with the standard "sleep to unfreeze" trick
  HDD    Host Protected Area: a hidden region at the end of the disk is opened (temporarily)
         so the overwrite reaches every sector

Only used for internal SATA/NVMe drives: ATA commands through cheap USB adapters can brick drives.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time

PASS = "NilErase"


def run(cmd: list[str], timeout: int = 60, check: bool = True) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip()
                           else f"{cmd[0]} failed ({r.returncode})")
    return r.stdout + r.stderr


# --------------------------------------------------------------------------- NVMe

def nvme_controller(path: str) -> str:
    """/dev/nvme0n1 -> /dev/nvme0"""
    m = re.match(r"(/dev/nvme\d+)", path)
    return m.group(1) if m else path


def parse_nvme_caps(id_ctrl: dict) -> dict:
    sanicap = int(id_ctrl.get("sanicap", 0))
    fna = int(id_ctrl.get("fna", 0))
    oacs = int(id_ctrl.get("oacs", 0))
    return {"sanitize_crypto": bool(sanicap & 0x1), "sanitize_block": bool(sanicap & 0x2),
            "format": bool(oacs & 0x2), "format_crypto": bool(oacs & 0x2) and bool(fna & 0x4)}


def nvme_caps(path: str) -> dict:
    try:
        return parse_nvme_caps(json.loads(run(["nvme", "id-ctrl", "-o", "json", nvme_controller(path)])))
    except Exception:
        return {"sanitize_crypto": False, "sanitize_block": False, "format": False, "format_crypto": False}


def nvme_sanitize(path: str, crypto: bool, progress, check_cancel=None, timeout_s: int = 6 * 3600) -> None:
    ctrl = nvme_controller(path)
    run(["nvme", "sanitize", ctrl, "-a", "0x04" if crypto else "0x02"], timeout=120)
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        time.sleep(2)
        log = json.loads(run(["nvme", "sanitize-log", "-o", "json", ctrl], timeout=30))
        entry = next(iter(log.values())) if log and isinstance(next(iter(log.values())), dict) else log
        sstat = int(entry.get("sstat", 0)) & 0x7
        sprog = int(entry.get("sprog", 0))
        if sstat == 1:          # completed successfully
            progress(100)
            return
        if sstat == 3:
            raise RuntimeError("The drive reported that sanitize failed")
        progress(min(99, sprog * 100 // 65535))
    raise RuntimeError("Sanitize did not finish in time")


def nvme_format(path: str, crypto: bool) -> None:
    run(["nvme", "format", path, f"--ses={2 if crypto else 1}", "--force"], timeout=3600)


# --------------------------------------------------------------------------- ATA

def parse_hdparm_identify(text: str) -> dict:
    """Security section of `hdparm -I`, e.g.
        Security:
                supported
        not     enabled
        not     locked
                frozen
                supported: enhanced erase
        2min for SECURITY ERASE UNIT. 2min for ENHANCED SECURITY ERASE UNIT.
    """
    sec = text.split("Security:", 1)[1].split("\n\n", 1)[0] if "Security:" in text else ""
    lines = [ln.split() for ln in sec.splitlines() if ln.strip()]

    def state(word: str) -> bool | None:
        for t in lines:
            if t and t[-1] == word and len(t) <= 2:
                return t[0] != "not"
        return None

    est = re.search(r"(\d+)min for SECURITY ERASE UNIT", sec)
    est_e = re.search(r"(\d+)min for ENHANCED SECURITY ERASE UNIT", sec)
    return {
        "secure_erase": bool(state("supported")),
        "enhanced": "supported: enhanced erase" in sec,
        "frozen": bool(state("frozen")),
        "locked": bool(state("locked")),
        "enabled": bool(state("enabled")),
        "minutes": int(est.group(1)) if est else 0,
        "minutes_enhanced": int(est_e.group(1)) if est_e else 0,
    }


def ata_info(path: str) -> dict:
    try:
        return parse_hdparm_identify(run(["hdparm", "-I", path], timeout=30))
    except Exception:
        return {"secure_erase": False, "enhanced": False, "frozen": False, "locked": False, "enabled": False,
                "minutes": 0, "minutes_enhanced": 0}


def unfreeze(path: str) -> bool:
    """Many laptops 'freeze' drive security at power-on. A short sleep and wake unfreezes it."""
    run(["rtcwake", "-m", "mem", "-s", "4"], timeout=60, check=False)
    time.sleep(3)
    return not ata_info(path)["frozen"]


def ata_secure_erase(path: str, enhanced: bool, minutes: int, progress, check_cancel=None) -> None:
    run(["hdparm", "--user-master", "u", "--security-set-pass", PASS, path], timeout=60)
    try:
        flag = "--security-erase-enhanced" if enhanced else "--security-erase"
        proc = subprocess.Popen(["hdparm", "--user-master", "u", flag, PASS, path],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        expect = max(60, minutes * 60)
        t0 = time.time()
        while proc.poll() is None:
            time.sleep(2)
            progress(min(99, int(100 * (time.time() - t0) / expect)))
        if proc.returncode != 0:
            raise RuntimeError((proc.stdout.read() or "").strip().splitlines()[-1:] or "Secure erase failed")
        progress(100)
    finally:
        # A successful erase clears the password itself. If anything failed, never leave the drive locked.
        if ata_info(path)["enabled"]:
            run(["hdparm", "--user-master", "u", "--security-disable", PASS, path], timeout=60, check=False)


# --------------------------------------------------------------------------- Host Protected Area

def parse_hpa(text: str) -> tuple[int, int] | None:
    m = re.search(r"max sectors\s*=\s*(\d+)/(\d+)", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def open_hpa(path: str) -> str:
    """If part of the disk is hidden, open it until the next power-off (volatile, nothing permanent)."""
    try:
        cur = parse_hpa(run(["hdparm", "-N", path], timeout=30))
    except Exception:
        return ""
    if not cur or cur[0] >= cur[1]:
        return ""
    run(["hdparm", "--yes-i-know-what-i-am-doing", "-N", str(cur[1]), path], timeout=60)
    name = os.path.basename(path)
    try:
        with open(f"/sys/block/{name}/device/rescan", "w") as f:
            f.write("1")
        time.sleep(1)
    except OSError:
        pass
    hidden = (cur[1] - cur[0]) * 512
    return f"Found and opened a hidden area of {hidden / 1e6:,.0f} MB at the end of the disk so it was erased too."


def device_size(path: str) -> int:
    try:
        return int(run(["blockdev", "--getsize64", path], timeout=10).strip())
    except Exception:
        return 0


def unmount_all(path: str) -> None:
    out = run(["lsblk", "-nrpo", "NAME,MOUNTPOINT", path], timeout=10, check=False)
    for line in out.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) == 2 and parts[1].strip():
            run(["umount", "-l", parts[0]], timeout=30, check=False)
    run(["swapoff", path], timeout=10, check=False)
