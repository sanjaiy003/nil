"""Linux (and Homebrew on a Mac): the helper programs Nil can't carry inside itself come from the
system's own official package repositories, installed and kept up to date by Nil automatically.

Linux distributions already ship smartmontools, libimobiledevice, usbmuxd, hdparm and nvme-cli, tested
for that exact system and updated with it. Nil asks the system's package manager for them (it runs as
root anyway), once at first start and then once a week for updates. The desktop's WebKit (what draws
Nil's window) is checked before the window opens.
"""
from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import threading
import time

SYSTEM = platform.system()

# what Nil uses -> package name per package manager
PACKAGES = {
    "apt": {"smartctl": "smartmontools", "ideviceinfo": "libimobiledevice-utils", "usbmuxd": "usbmuxd",
            "hdparm": "hdparm", "nvme": "nvme-cli", "parted": "parted", "mkfs.exfat": "exfatprogs",
            "mkfs.vfat": "dosfstools", "mkfs.ntfs": "ntfs-3g"},
    "dnf": {"smartctl": "smartmontools", "ideviceinfo": "libimobiledevice-utils", "usbmuxd": "usbmuxd",
            "hdparm": "hdparm", "nvme": "nvme-cli", "parted": "parted", "mkfs.exfat": "exfatprogs",
            "mkfs.vfat": "dosfstools", "mkfs.ntfs": "ntfsprogs"},
    "zypper": {"smartctl": "smartmontools", "ideviceinfo": "libimobiledevice-tools", "usbmuxd": "usbmuxd",
               "hdparm": "hdparm", "nvme": "nvme-cli", "parted": "parted", "mkfs.exfat": "exfatprogs",
               "mkfs.vfat": "dosfstools", "mkfs.ntfs": "ntfs-3g"},
    "pacman": {"smartctl": "smartmontools", "ideviceinfo": "libimobiledevice", "usbmuxd": "usbmuxd",
               "hdparm": "hdparm", "nvme": "nvme-cli", "parted": "parted", "mkfs.exfat": "exfatprogs",
               "mkfs.vfat": "dosfstools", "mkfs.ntfs": "ntfs-3g"},
}
WEBKIT = {"apt": ["gir1.2-webkit2-4.1", "libwebkit2gtk-4.1-0"], "dnf": ["webkit2gtk4.1"],
          "zypper": ["typelib-1_0-WebKit2-4_1", "libwebkit2gtk-4_1-0"], "pacman": ["webkit2gtk-4.1"]}
REFRESH = 7 * 86400

state = {"working": False, "error": None, "manager": None, "done_at": 0}


def manager() -> str | None:
    for m in ("apt-get", "dnf", "zypper", "pacman"):
        if shutil.which(m):
            return {"apt-get": "apt"}.get(m, m)
    return None


def _cmd(mgr: str, pkgs: list[str], refresh: bool) -> list[list[str]]:
    env_apt = ["env", "DEBIAN_FRONTEND=noninteractive"]
    if mgr == "apt":
        return ([env_apt + ["apt-get", "update", "-q"]] if refresh else []) + \
               [env_apt + ["apt-get", "install", "-y", "-q", "--no-install-recommends"] + pkgs]
    if mgr == "dnf":
        return [["dnf", "install", "-y", "--best"] + pkgs] + ([["dnf", "upgrade", "-y"] + pkgs] if refresh else [])
    if mgr == "zypper":
        return [["zypper", "--non-interactive", "install", "--no-recommends"] + pkgs]
    if mgr == "pacman":
        return [["pacman", "-S", "--needed", "--noconfirm"] + pkgs]
    return []


def install(pkgs: list[str], refresh: bool = True, timeout: int = 1800) -> bool:
    mgr = manager()
    if not mgr or not pkgs:
        return False
    ok = True
    for c in _cmd(mgr, pkgs, refresh):
        r = subprocess.run(c, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            ok = False
            logging.warning("packages: %s failed: %s", " ".join(c[:4]), (r.stderr or r.stdout)[-400:])
    return ok


def missing_tools() -> list[str]:
    mgr = manager()
    if not mgr:
        return []
    want = PACKAGES[mgr]
    return [pkg for tool, pkg in want.items() if not shutil.which(tool) and not os.path.exists(f"/usr/sbin/{tool}")]


def _stamp() -> str:
    from . import paths
    return paths.sub("packages.stamp")


def keep_up_to_date() -> None:
    """Background: install what's missing now, and update all of Nil's packages once a week."""
    if SYSTEM != "Linux" or os.geteuid() != 0 or os.environ.get("NIL_BOOT") == "1":
        return
    mgr = manager()
    state["manager"] = mgr
    if not mgr:
        state["error"] = "Nil couldn't find this system's package manager, so drive health and iPhone support aren't available."
        return

    def run():
        while True:
            try:
                last = os.path.getmtime(_stamp()) if os.path.exists(_stamp()) else 0
                need = missing_tools()
                due = time.time() - last > REFRESH
                if need or due:
                    state.update(working=bool(need), error=None)
                    pkgs = sorted(set(PACKAGES[mgr].values())) if due else need
                    ok = install(pkgs, refresh=True)
                    if ok:
                        open(_stamp(), "w").write(str(time.time()))
                        if shutil.which("systemctl") and shutil.which("usbmuxd"):
                            subprocess.run(["systemctl", "start", "usbmuxd"], capture_output=True)
                    else:
                        state["error"] = "Couldn't install some helper tools. Nil tries again later."
                state.update(working=False, done_at=time.time())
            except Exception as e:
                logging.warning("packages: %s", e)
                state["working"] = False
            time.sleep(6 * 3600)

    threading.Thread(target=run, name="nil-packages", daemon=True).start()


def ensure_webkit() -> None:
    """Before Nil's window opens on Linux: the desktop must have WebKitGTK 4.1. Install it if not."""
    if SYSTEM != "Linux":
        return
    try:
        import gi
        gi.require_version("WebKit2", "4.1")
        from gi.repository import WebKit2  # noqa: F401
        return
    except Exception:
        pass
    mgr = manager()
    if not mgr or os.geteuid() != 0:
        return
    print("Nil is installing the web view it needs to draw its window (one time)...", flush=True)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "Nil", "Setting up for the first time. This takes a minute."], capture_output=True)
    install(WEBKIT[mgr], refresh=True)


# --------------------------------------------------------------------------- macOS: Homebrew, if the Mac has it
def brew_install(formulas: list[str]) -> bool:
    """Nil runs as root on a Mac, and Homebrew refuses root, so ask it as the signed-in person."""
    user = os.environ.get("SUDO_USER")
    brew = next((b for b in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if os.path.exists(b)), None)
    if not brew or not user:
        return False
    r = subprocess.run(["sudo", "-u", user, brew, "install"] + formulas, capture_output=True, text=True, timeout=1800)
    return r.returncode == 0


def mac_fallback() -> None:
    """If this Mac's copy of Nil lacks a helper (its release build couldn't make it), use Homebrew when present."""
    if SYSTEM != "Darwin":
        return
    from . import tools
    want = [f for f, t in (("smartmontools", "smartctl"), ("libimobiledevice", "ideviceinfo")) if not tools.find(t)]
    if want:
        threading.Thread(target=brew_install, args=(want,), daemon=True).start()
