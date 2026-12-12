"""Phones over USB.

A desktop app cannot press "factory reset" on a modern phone - Android and iOS
block that on purpose. What it CAN do is the part people get wrong:

  * check the phone is encrypted (then a reset destroys the key = data gone)
  * for old, unencrypted Android: overwrite all free space before the reset
  * check accounts are removed so the buyer isn't locked out
  * walk the user through the reset and grade the result

Android uses adb, which Nil downloads and keeps up to date itself (see tools.py).
iPhone uses libimobiledevice's ideviceinfo when available.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import time

from . import detect
from .wipe import BEST_EFFORT, VERIFIED, Cancelled, Job

CONFIRMED = "CONFIRMED"   # the steps were done on the phone and confirmed by the user; Nil couldn't check them itself

# Account types that lock a reset phone to its old owner (Factory Reset Protection and friends).
LOCKING_ACCOUNTS = {"com.google": "Google", "com.xiaomi": "Mi account", "com.osp.app.signin": "Samsung account",
                    "com.huawei.hwid": "HUAWEI ID", "com.heytap": "OPPO / realme (HeyTap)", "com.coloros": "OPPO account",
                    "com.bbk.account": "vivo account", "com.oneplus": "OnePlus account", "com.motorola": "Motorola ID"}


def locking_accounts(accounts: list[dict]) -> list[dict]:
    out = []
    for a in accounts or []:
        brand = next((v for k, v in LOCKING_ACCOUNTS.items() if a.get("type", "").startswith(k)), None)
        if brand:
            out.append({**a, "brand": brand})
    return out

SYSTEM = platform.system()


def _tool(name: str) -> str | None:
    from . import tools
    return tools.find(name)


def _run(args: list[str], timeout: int = 30) -> str:
    flags = 0x08000000 if SYSTEM == "Windows" else 0
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"{args[0]} failed")
    return r.stdout


# --------------------------------------------------------------------------- Android

def _adb(serial: str, *args: str, timeout: int = 30) -> str:
    adb = _tool("adb")
    if not adb:
        raise RuntimeError("adb not found")
    return _run([adb, "-s", serial, *args], timeout=timeout)


def _android_list() -> list[dict]:
    adb = _tool("adb")
    if not adb:
        return []
    out = _run([adb, "devices", "-l"])
    phones = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = next((p.split(":", 1)[1].replace("_", " ") for p in parts if p.startswith("model:")), "Android phone")
        phones.append({"id": f"and-{serial}", "serial": serial, "platform": "android", "name": model,
                       "state": state, "demo": False})
    return phones


def _android_inspect(phone: dict) -> dict:
    s = phone["serial"]
    if phone["state"] == "unauthorized":
        return {**phone, "needs": "Tap “Allow USB debugging” on the phone, then refresh."}
    props = {}
    for line in _adb(s, "shell", "getprop").splitlines():      # one call, every property
        m = re.match(r"\[([^\]]+)\]: \[(.*)\]", line.strip())
        if m:
            props[m.group(1)] = m.group(2)
    try:
        storage = detect.phone_storage(_adb(s, "shell", "ls", "/sys/block"))
    except RuntimeError:
        storage = ""
    accounts = re.findall(r"Account \{name=([^,]+), type=([^}]+)\}", _adb(s, "shell", "dumpsys", "account"))
    free_kb = _free_kb(s, "/sdcard/") or _free_kb(s, "/data")
    same = _same_partition(s)
    return {
        **phone,
        "name": detect.android_name(props),
        "model": props.get("ro.product.model", ""),
        "os": f"Android {props.get('ro.build.version.release', '?')}",
        "storage": storage,
        "encrypted": props.get("ro.crypto.state") == "encrypted",
        "encryption_type": {"file": "File-based", "block": "Full-disk"}.get(props.get("ro.crypto.type", ""), "None"),
        "accounts": [{"name": n, "type": t} for n, t in accounts],
        "free_bytes": free_kb * 1024,
        "fill_reaches_apps": same,
    }


def _free_kb(serial: str, path: str) -> int:
    """Free space in KB. Old toolbox `df` has no -k and prints sizes like 1.2G, so handle both."""
    try:
        lines = _adb(serial, "shell", "df", path).splitlines()
    except RuntimeError:
        return 0
    for line in reversed(lines):
        cols = line.split()
        if len(cols) >= 4 and not cols[0].startswith("Filesystem"):
            for cand in (cols[3], cols[-3] if len(cols) >= 6 else ""):
                kb = _to_kb(cand)
                if kb:
                    return kb
    return 0


def _to_kb(v: str) -> int:
    m = re.fullmatch(r"([\d.]+)([KMGT]?)", v or "")
    if not m:
        return 0
    n = float(m.group(1))
    return int(n * {"": 1, "K": 1, "M": 1024, "G": 1024**2, "T": 1024**3}[m.group(2)])


def _same_partition(serial: str) -> bool:
    """On Android 4.4+ /sdcard lives on the /data partition, so filling it also buries deleted app data.
    Very old phones keep them apart."""
    try:
        a = _adb(serial, "shell", "stat", "-c", "%d", "/data").strip()
        b = _adb(serial, "shell", "stat", "-c", "%d", "/sdcard/").strip()
        return bool(a) and a == b or "emulated" in _adb(serial, "shell", "readlink", "-f", "/sdcard")
    except RuntimeError:
        return True


# --------------------------------------------------------------------------- iPhone

def _iphone_list() -> list[dict]:
    idevice_id = _tool("idevice_id")
    info = _tool("ideviceinfo")
    if not (idevice_id and info):
        return []
    phones = []
    for udid in _run([idevice_id, "-l"]).split():
        try:
            name = _run([info, "-u", udid, "-k", "DeviceName"]).strip()
            version = _run([info, "-u", udid, "-k", "ProductVersion"]).strip()
            ptype = _run([info, "-u", udid, "-k", "ProductType"]).strip()
        except RuntimeError:
            name, version, ptype = "iPhone (tap Trust on the phone)", "?", ""
        phones.append({"id": f"ios-{udid}", "serial": udid, "platform": "ios",
                       "name": detect.iphone_name(ptype, name), "device_name": name, "storage": "NVMe flash",
                       "model": ptype, "os": f"iOS {version}", "encrypted": True, "accounts": [],
                       "state": "device", "demo": False})
    return phones


# --------------------------------------------------------------------------- demo

DEMO_PHONES = [
    {"id": "demo-pixel", "serial": "28141FDH2000GZ", "platform": "android", "name": "Google Pixel 7",
     "model": "GVU6C", "storage": "UFS", "os": "Android 15", "encrypted": True, "encryption_type": "File-based",
     "accounts": [{"name": "ravi.k@gmail.com", "type": "com.google"}], "free_bytes": 61_400_000_000,
     "state": "device", "demo": True},
    {"id": "demo-oldandroid", "serial": "4d00a1b2c3", "platform": "android", "name": "Samsung Galaxy J2",
     "model": "SM-J200G", "storage": "eMMC", "os": "Android 5.1", "encrypted": False, "encryption_type": "None",
     "accounts": [], "free_bytes": 3_100_000_000, "state": "device", "demo": True},
    {"id": "demo-iphone", "serial": "00008110-001A2B3C4D5E", "platform": "ios", "name": "iPhone 13",
     "model": "iPhone14,5", "storage": "NVMe flash", "os": "iOS 18.2", "encrypted": True, "accounts": [], "state": "device", "demo": True},
]


def list_phones(demo: bool) -> list[dict]:
    if demo:
        return [dict(p) for p in DEMO_PHONES]
    phones = []
    for fn in (_android_list, _iphone_list):
        try:
            phones += fn()
        except Exception:
            pass
    return phones


def inspect(phone: dict) -> dict:
    if phone["demo"] or phone["platform"] == "ios":
        return phone
    return _android_inspect(phone)


def plan(phone: dict) -> dict:
    """Ordered checklist for this exact phone, plus the grade it can reach."""
    if phone["platform"] == "ios":
        steps = [
            ("backup", "Back up anything you want to keep", "iCloud or your computer — after this, it is gone."),
            ("signout", "Sign out of your Apple ID", "Settings › your name › Sign Out. This turns off Find My, "
                                                     "so the buyer isn't stuck on Activation Lock."),
            ("esim", "Decide what to do with your eSIM", "During erase, choose to remove it unless you're moving it."),
            ("erase", "Erase All Content and Settings",
             "Settings › General › Transfer or Reset iPhone › Erase All Content and Settings."),
        ]
        why = ("Every iPhone encrypts its storage in hardware. Erasing destroys the key, "
               "so the old data becomes permanently unreadable.")
        steps.append(("check", "Connect the erased iPhone again",
                      "Nil checks that it's back at the Hello screen. Then you get a Verified certificate."))
        return {"grade": VERIFIED, "why": why, "verifiable": True,
                "steps": [dict(zip(("id", "title", "detail"), s)) for s in steps]}

    steps = [("backup", "Back up anything you want to keep", "Photos, WhatsApp chats, contacts — after this, it's gone.")]
    locks = locking_accounts(phone.get("accounts"))
    if locks:
        names = ", ".join(f"{a['name']} ({a['brand']})" for a in locks)
        steps.append(("accounts", f"Remove {names}",
                      "Settings › Accounts › remove each one, and turn off Find My Device / Find device. Otherwise "
                      "the buyer gets stuck on “Verify your account” after the reset."))
    steps.append(("sdcard", "Take out the SIM and memory card",
                  "Wipe the memory card separately in the Drives tab — a phone reset never touches it."))
    if not phone.get("encrypted"):
        steps.append(("fill", "Overwrite free space",
                      "This phone is NOT encrypted, so deleted files are still in its storage. "
                      "Nil fills every free byte with junk to bury them, then removes the junk."))
    steps.append(("reset", "Factory reset",
                  "Settings › System › Reset options › Erase all data (factory reset)."))
    if phone.get("encrypted"):
        why = ("This phone is encrypted. A factory reset destroys the key, so old data is permanently unreadable. "
               "After the reset Android turns USB debugging off, so Nil can't check the phone itself: the certificate "
               "will say the reset was confirmed by you.")
        grade = CONFIRMED
    else:
        why = ("This phone is not encrypted. Overwriting free space and then resetting removes everything "
               "software can reach; flash spare areas may keep fragments that only a lab could read.")
        if phone.get("fill_reaches_apps") is False:
            why += (" On this old phone, apps keep their data in a separate area the overwrite can't reach, so "
                    "deleted app data (like old chats) may survive.")
        grade = BEST_EFFORT
    return {"grade": grade, "why": why, "steps": [dict(zip(("id", "title", "detail"), s)) for s in steps]}


# --------------------------------------------------------------------------- free-space fill

FILL_DIR = "/sdcard/.nil_fill"
FILL_STEP_MB = 256


def run_fill(job: Job):
    """Fill /data's free space with junk files, then delete them. Uses Job for progress."""
    phone = job.device
    try:
        free = phone.get("free_bytes") or 0
        job.method_used = "fill"
        job.phase, job.phase_label, job.total, job.done = "fill", "Filling free space with junk", free, 0
        t0 = time.time()
        if phone["demo"]:
            step = max(free // 120, 1)
            while job.done < free:
                job.check()
                time.sleep(0.03)
                job.done = min(free, job.done + step)
                job.speed = job.done / max(time.time() - t0, 0.01)
        else:
            # Phones before Android 7 always report "success" from adb shell, even when storage is full,
            # so progress is measured by free space, never by the command's result.
            s = phone["serial"]
            _adb(s, "shell", "mkdir", "-p", FILL_DIR)
            start_free = (_free_kb(s, "/sdcard/") or 0) * 1024
            job.total = max(start_free, 1)
            i, stalled = 0, 0
            while True:
                job.check()
                _adb(s, "shell", f"dd if=/dev/zero of={FILL_DIR}/f{i} bs=1048576 count={FILL_STEP_MB} 2>/dev/null; echo",
                     timeout=900)
                i += 1
                free = (_free_kb(s, "/sdcard/") or 0) * 1024
                job.done = max(0, start_free - free)
                job.speed = job.done / max(time.time() - t0, 0.01)
                if free < 8 * 1024 * 1024:          # under 8 MB left: full
                    break
                stalled = stalled + 1 if job.done <= getattr(job, "_last_done", -1) else 0
                job._last_done = job.done
                if stalled >= 3:
                    raise RuntimeError("The phone stopped accepting data before it was full")
                if i > 100000:
                    raise RuntimeError("Free-space overwrite didn't finish")
            job.done = job.total
        job.phase, job.phase_label = "cleanup", "Removing the junk files"
        if not phone["demo"]:
            _adb(phone["serial"], "shell", "rm", "-rf", FILL_DIR, timeout=300)
        job.verify_summary = f"Overwrote {job.total:,} bytes of free space."
        job.grade, job.state = BEST_EFFORT, "done"
    except Cancelled:
        job.state, job.grade = "cancelled", "FAILED"
        job.error = "Stopped. Run it again before resetting."
        if not phone["demo"]:
            try:
                _adb(phone["serial"], "shell", "rm", "-rf", FILL_DIR)
            except Exception:
                pass
    except Exception as e:
        job.state, job.grade, job.error = "failed", "FAILED", str(e)
    finally:
        job.finished = time.time()


def iphone_erased(phone: dict) -> bool:
    """After 'Erase All Content and Settings' the phone reports it isn't activated (Hello screen)."""
    if phone["demo"]:
        return True
    info = _tool("ideviceinfo")
    if not info:
        return False
    try:
        return _run([info, "-u", phone["serial"], "-k", "ActivationState"]).strip() == "Unactivated"
    except RuntimeError:
        return False


def reboot_to_recovery(phone: dict) -> None:
    if not phone["demo"]:
        _adb(phone["serial"], "reboot", "recovery")
