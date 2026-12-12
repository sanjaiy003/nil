"""Helper programs Nil uses, set up by Nil itself so nobody has to install or copy anything.

  adb          Android phones           from Google's platform-tools
  smartctl     drive health             from the smartmontools project
  ideviceinfo  iPhones (Windows)        from the libimobiledevice Windows builds

Where Nil looks, in order:
  1. its own tools folder inside the locked-down data folder (paths.py). Only filled from Nil's
     signed update file, with a checksum for every download, and every file is checked again
     against the list Nil wrote when it installed them. Anything added or changed there is thrown away.
  2. the copies built into Nil (build.bat / build.sh fetch them from the official sources)
  3. whatever is installed on the computer (PATH), e.g. smartctl from a Linux package
"""
from __future__ import annotations

import glob
import hashlib
import io
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

SYSTEM = platform.system()
PLAT = {"Windows": "windows", "Darwin": "darwin"}.get(SYSTEM, "linux")
NO_WINDOW = 0x08000000 if SYSTEM == "Windows" else 0
EXE = ".exe" if SYSTEM == "Windows" else ""

# What each helper provides, per tool folder. Paths are relative to that tool's folder.
PROVIDES = {
    "android": {"adb": f"platform-tools/adb{EXE}"},
    "health": {"smartctl": f"bin/smartctl{EXE}"},
    "iphone": {"ideviceinfo": f"ideviceinfo{EXE}", "idevice_id": f"idevice_id{EXE}"},
}
WHAT = {"android": "Android support", "health": "Drive health check", "iphone": "iPhone support"}

# Official sources, used when building Nil (a trusted machine), per platform.
BUILD_SOURCES = {
    "windows": {
        "android": {"zip": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip", "signer": "Google"},
        "health": {"github": ("smartmontools/smartmontools", r"win32-setup\.exe$"), "installer": True, "signer": "*"},
        "iphone": {"github": ("libimobiledevice-win32/imobiledevice-net", r"win-x64\.zip$")},
    },
    # smartctl and the iPhone tools for Macs are built from their official source code by Nil's release
    # build (ci/mac-tools.sh) and put next to this; nothing to download here.
    "darwin": {"android": {"zip": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip"}},
    # on Linux smartctl and the iPhone tools come from the system's own packages (syspkgs.py)
    "linux": {"android": {"zip": "https://dl.google.com/android/repository/platform-tools-latest-linux.zip"}},
}
UA = {"User-Agent": "Nil"}


def home() -> str:
    from . import paths
    return paths.sub("tools")


def _bundled() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "tools")


# --------------------------------------------------------------------------- integrity of Nil's own copies
def _hash(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _inventory(folder: str) -> dict:
    out = {}
    for base, _, files in os.walk(folder):
        for f in files:
            if f == ".nil-tool.json":
                continue
            p = os.path.join(base, f)
            out[os.path.relpath(p, folder).replace(os.sep, "/")] = _hash(p)
    return out


def _stamp(folder: str) -> dict:
    try:
        return json.load(open(os.path.join(folder, ".nil-tool.json")))
    except (OSError, ValueError):
        return {}


def _write_stamp(folder: str, **info) -> None:
    info.setdefault("at", time.time())
    info["files"] = _inventory(folder)
    with open(os.path.join(folder, ".nil-tool.json"), "w") as f:
        json.dump(info, f)


_checked: dict[str, bool] = {}


def _intact(folder: str) -> bool:
    """Every file is one Nil installed and none has changed. Otherwise the folder is removed."""
    if folder in _checked:
        return _checked[folder]
    ok = False
    if os.path.isdir(folder):
        want = _stamp(folder).get("files")
        ok = bool(want) and _inventory(folder) == want
        if not ok:
            logging.warning("tools: %s was changed by something other than Nil; removing it", folder)
            shutil.rmtree(folder, ignore_errors=True)
    _checked[folder] = ok
    return ok


def find(name: str) -> str | None:
    """Full path to a helper program, or None."""
    p = _find(name)
    if p or SYSTEM == "Windows":
        return p
    for d in ("/usr/sbin", "/sbin", "/usr/local/sbin", "/opt/homebrew/bin", "/usr/local/bin"):   # root's PATH is short
        if os.path.exists(os.path.join(d, name)):
            return os.path.join(d, name)
    return None


def _find(name: str) -> str | None:
    for key, prov in PROVIDES.items():
        rel = prov.get(name)
        if not rel:
            continue
        own = os.path.join(home(), key)
        if os.path.isdir(own) and _intact(own):
            p = os.path.join(own, *rel.split("/"))
            if os.path.exists(p):
                return p
        p = os.path.join(_bundled(), key, *rel.split("/"))
        if os.path.exists(p):
            return p
    return shutil.which(name)


# --------------------------------------------------------------------------- state shown in the app
_state: dict[str, dict] = {}


def _set(key: str, **kw) -> None:
    _state[key] = {**_state.get(key, {}), **kw}


def status() -> dict:
    out = {}
    sys_state = {}
    if SYSTEM == "Linux":
        from . import syspkgs
        sys_state = {"working": syspkgs.state["working"], "error": syspkgs.state["error"]}
    for key, prov in PROVIDES.items():
        ready = all(find(n) for n in prov)
        st = {"what": WHAT[key], "ready": ready, **sys_state, **_state.get(key, {})}
        if ready:
            st.pop("error", None)
        elif not st.get("working") and not st.get("error"):
            st["missing"] = True
        out[key] = st
    return out


# --------------------------------------------------------------------------- installing a download
def _get(url: str, timeout: int = 60) -> bytes:
    headers = dict(UA)
    if "api.github.com" in url and os.environ.get("GH_TOKEN"):     # builds on GitHub: anonymous API use is limited
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read()


def _github_asset(repo: str, pattern: str) -> tuple[str, str]:
    rel = json.loads(_get(f"https://api.github.com/repos/{repo}/releases/latest", 30))
    for a in rel.get("assets", []):
        if re.search(pattern, a["name"]):
            return a["browser_download_url"], rel.get("tag_name", "")
    raise RuntimeError(f"no download found in {repo}")


def signer(path: str) -> tuple[str, str]:
    """Windows: (signature status, signer subject) of a file."""
    if SYSTEM != "Windows":
        return "Valid", ""
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "$s = Get-AuthenticodeSignature -LiteralPath $env:NIL_P; \"$($s.Status)|$($s.SignerCertificate.Subject)\""],
                       capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW, env={**os.environ, "NIL_P": path})
    status, _, subject = r.stdout.strip().partition("|")
    return status, subject


def _signed_by(path: str, who: str) -> bool:
    status, subject = signer(path)
    return status == "Valid" and (who == "*" or who.lower() in subject.lower())


def _install(key: str, data: bytes, root: str, kind: str, version: str, url: str, signer_name: str | None) -> None:
    os.makedirs(root, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=f".nil-{key}-", dir=root)
    folder = os.path.join(root, key)
    check = list(PROVIDES[key].values())[0]
    try:
        if kind == "installer":                       # smartmontools' Windows installer: install, keep bin\, uninstall
            exe = os.path.join(tmp, "setup.exe")
            with open(exe, "wb") as f:
                f.write(data)
            if signer_name and not _signed_by(exe, signer_name):
                raise RuntimeError("the installer isn't properly signed")
            target = os.path.join(tmp, "out")
            # RunAsInvoker: unpack without asking for admin rights (the build doesn't run as admin; nothing
            # outside the temporary folder is needed, the installer's registry entries are undone below)
            subprocess.run([exe, "/S", f"/D={target}"], timeout=600, check=True, creationflags=NO_WINDOW,
                           env={**os.environ, "__COMPAT_LAYER": "RunAsInvoker"})
            staged = os.path.join(tmp, "keep")
            shutil.copytree(os.path.join(target, "bin"), os.path.join(staged, "bin"))
            for u in glob.glob(os.path.join(target, "uninst*.exe")):
                subprocess.run([u, "/S", f"_?={target}"], timeout=300, creationflags=NO_WINDOW,
                               env={**os.environ, "__COMPAT_LAYER": "RunAsInvoker"})
        else:
            staged = os.path.join(tmp, "out")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for m in z.namelist():                # no "../" tricks
                    if m.startswith(("/", "\\")) or ".." in m.replace("\\", "/").split("/"):
                        raise RuntimeError("unsafe file name in the download")
                z.extractall(staged)
            if not os.path.exists(os.path.join(staged, *check.split("/"))):
                inner = [os.path.join(staged, d) for d in os.listdir(staged)]
                if len(inner) == 1 and os.path.isdir(inner[0]):
                    staged = inner[0]
        exe_path = os.path.join(staged, *check.split("/"))
        if not os.path.exists(exe_path):
            raise RuntimeError("the download didn't contain " + check)
        if SYSTEM != "Windows":
            for p in glob.glob(os.path.join(os.path.dirname(exe_path), "*")):
                if os.path.isfile(p):
                    os.chmod(p, 0o755)
        if kind != "installer" and signer_name and not _signed_by(exe_path, signer_name):
            raise RuntimeError(f"{os.path.basename(exe_path)} isn't signed by {signer_name}")
        old = folder + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(folder):
            _stop_adb(folder)
            os.replace(folder, old)
        shutil.move(staged, folder)
        shutil.rmtree(old, ignore_errors=True)
        _write_stamp(folder, url=url, version=version)
        _checked.pop(folder, None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _stop_adb(folder: str) -> None:
    adb = os.path.join(folder, *PROVIDES["android"]["adb"].split("/"))
    if os.path.exists(adb):
        subprocess.run([adb, "kill-server"], capture_output=True, timeout=15, creationflags=NO_WINDOW)


def fetch_for_build(dest: str) -> list[str]:
    """build.bat / build.sh: get the current helpers for this platform from their official sources."""
    dest = os.path.abspath(dest)
    missing = []
    for key, src in BUILD_SOURCES[PLAT].items():
        try:
            if "zip" in src:
                url, version, kind = src["zip"], "", "zip"
            else:
                url, version = _github_asset(*src["github"])
                kind = "installer" if src.get("installer") else "zip"
            logging.info("tools: downloading %s from %s", key, url)
            _install(key, _get(url, 600), dest, kind, version, url, src.get("signer"))
        except Exception as e:
            logging.warning("tools: couldn't get %s: %s", key, e)
            missing.append(key)
    return missing


def apply_manifest(entries: dict | None) -> None:
    """Called by the updater with the 'tools' part of Nil's signed update file:
    {"android-windows": {"url", "sha256", "version", "kind"}, ...}. Downloads only what changed,
    and only if the download matches the checksum Nil's release key signed."""
    for key in PROVIDES:
        e = (entries or {}).get(f"{key}-{PLAT}")
        if not e:
            continue
        folder = os.path.join(home(), key)
        if os.path.isdir(folder) and _intact(folder) and _stamp(folder).get("sha256") == e["sha256"]:
            continue
        _set(key, working=True, error=None)
        try:
            data = _get(e["url"], 600)
            if hashlib.sha256(data).hexdigest() != e["sha256"].lower():
                raise RuntimeError("download damaged (checksum mismatch)")
            _install(key, data, home(), e.get("kind", "zip"), e.get("version", ""), e["url"], e.get("signer"))
            st = _stamp(folder)
            st["sha256"] = e["sha256"].lower()
            with open(os.path.join(folder, ".nil-tool.json"), "w") as f:
                json.dump(st, f)
            logging.info("tools: %s updated to %s", key, e.get("version", ""))
        except Exception as ex:
            logging.warning("tools: couldn't update %s: %s", key, ex)
            _set(key, error="Couldn't update it. Nil keeps using the copy built into it.")
        finally:
            _set(key, working=False)


# --------------------------------------------------------------------------- Apple's USB service (Windows)
_apple = {"working": False, "error": None}


def apple_service_ok() -> bool:
    if SYSTEM != "Windows":
        return True
    r = subprocess.run(["sc", "query", "Apple Mobile Device Service"], capture_output=True, text=True,
                       creationflags=NO_WINDOW)
    return r.returncode == 0


def iphone_plugged_in() -> bool:
    if SYSTEM != "Windows":
        return False
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "@(Get-PnpDevice -PresentOnly | Where-Object InstanceId -like 'USB\\VID_05AC*').Count"],
                       capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
    return r.stdout.strip() not in ("", "0")


def ensure_apple_service() -> dict:
    """Installs Apple's own "Apple Devices" app (Microsoft Store, through winget) when an iPhone needs it."""
    if apple_service_ok():
        return {"ready": True}
    if not _apple["working"] and not _apple.get("tried"):
        _apple.update(working=True, tried=True, error=None)

        def run():
            try:
                subprocess.run(["winget", "install", "--id", "9NP83LWLPZ9K", "--source", "msstore", "--silent",
                                "--accept-package-agreements", "--accept-source-agreements"],
                               capture_output=True, text=True, timeout=1800, creationflags=NO_WINDOW)
                if not apple_service_ok():
                    _apple["error"] = "Couldn't set up iPhone support automatically. Install Apple Devices from the Microsoft Store."
            except Exception as e:
                logging.warning("tools: Apple Devices install failed: %s", e)
                _apple["error"] = "Couldn't set up iPhone support automatically. Install Apple Devices from the Microsoft Store."
            finally:
                _apple["working"] = False

        threading.Thread(target=run, daemon=True).start()
    return {"ready": False, "working": _apple["working"], "error": _apple["error"]}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    missing = fetch_for_build(sys.argv[1] if len(sys.argv) > 1 else "tools")
    print("Missing:", ", ".join(missing) if missing else "nothing")
