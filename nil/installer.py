"""Put Nil on this computer properly: a fixed place, a Start menu / Applications / app menu entry,
and a way to remove it again. Nil's updates then replace that installed copy.

  Windows  C:\\Program Files\\Nil\\Nil.exe, Start menu and desktop shortcuts, listed in Settings > Apps
  macOS    /Applications/Nil.app
  Linux    /opt/nil/Nil.AppImage and an app-menu entry
"""
from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import sys

SYSTEM = platform.system()
NO_WINDOW = 0x08000000 if SYSTEM == "Windows" else 0
UNINSTALL_KEY = r"HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall\Nil"


def target() -> str:
    if SYSTEM == "Windows":
        return os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Nil", "Nil.exe")
    if SYSTEM == "Darwin":
        return "/Applications/Nil.app"
    return "/opt/nil/Nil.AppImage"


def _me() -> str:
    from .update import current_app
    return current_app()


def status(demo: bool = False) -> dict:
    frozen = getattr(sys, "frozen", False)
    here = os.path.normcase(os.path.realpath(_me())) if frozen else ""
    installed = os.path.exists(target())
    return {"installed": installed, "running_installed": bool(here) and here == os.path.normcase(os.path.realpath(target())),
            "can_install": frozen and not demo, "where": target()}


def _ps(script: str) -> None:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=120,
                       creationflags=NO_WINDOW, env={**os.environ})
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "PowerShell failed").strip().splitlines()[-1])


def install() -> dict:
    if not getattr(sys, "frozen", False):
        return {"error": "Only the packaged Nil can be installed."}
    src, dst = _me(), target()
    try:
        if os.path.normcase(os.path.realpath(src)) == os.path.normcase(os.path.realpath(dst)):
            return {"ok": True, "where": dst, "already": True}
        if SYSTEM == "Windows":
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                from .update import swap_in
                swap_in(src, dst)
            else:
                shutil.copy2(src, dst)
            env = {"NIL_EXE": dst}
            os.environ.update(env)
            _ps("$s = New-Object -ComObject WScript.Shell; "
                "foreach ($p in @([Environment]::GetFolderPath('CommonPrograms'), [Environment]::GetFolderPath('CommonDesktopDirectory'))) {"
                " $l = $s.CreateShortcut((Join-Path $p 'Nil.lnk')); $l.TargetPath = $env:NIL_EXE;"
                " $l.WorkingDirectory = Split-Path $env:NIL_EXE; $l.Description = 'Erase drives, phones and laptops so nothing comes back';"
                " $l.Save() }")
            from .api import VERSION
            for name, kind, value in (("DisplayName", "REG_SZ", "Nil"), ("DisplayVersion", "REG_SZ", VERSION),
                                      ("Publisher", "REG_SZ", "Nil"), ("DisplayIcon", "REG_SZ", dst),
                                      ("UninstallString", "REG_SZ", f'"{dst}" --uninstall'),
                                      ("InstallLocation", "REG_SZ", os.path.dirname(dst)),
                                      ("NoModify", "REG_DWORD", "1"), ("NoRepair", "REG_DWORD", "1")):
                subprocess.run(["reg", "add", UNINSTALL_KEY, "/v", name, "/t", kind, "/d", value, "/f"],
                               capture_output=True, creationflags=NO_WINDOW)
        elif SYSTEM == "Darwin":
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst, symlinks=True)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            os.chmod(dst, 0o755)
            icon = os.path.join(os.path.dirname(dst), "nil.png")
            base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            if os.path.exists(os.path.join(base, "assets", "nil.png")):
                shutil.copy2(os.path.join(base, "assets", "nil.png"), icon)
            with open("/usr/share/applications/nil.desktop", "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Nil\nComment=Erase drives, phones and laptops so nothing comes back\n"
                        f"Exec={dst}\nIcon={icon}\nCategories=System;Utility;\nTerminal=false\n")
        logging.info("installed Nil to %s", dst)
        return {"ok": True, "where": dst}
    except Exception as e:
        logging.exception("install failed")
        return {"error": f"Couldn't install Nil: {e}"}


def uninstall() -> None:
    """`Nil --uninstall` (from Windows Settings > Apps). Certificates in Documents are kept."""
    dst = target()
    if SYSTEM == "Windows":
        _ps("foreach ($p in @([Environment]::GetFolderPath('CommonPrograms'), [Environment]::GetFolderPath('CommonDesktopDirectory'))) {"
            " Remove-Item -LiteralPath (Join-Path $p 'Nil.lnk') -ErrorAction SilentlyContinue }")
        subprocess.run(["reg", "delete", UNINSTALL_KEY, "/f"], capture_output=True, creationflags=NO_WINDOW)
        from . import paths
        folder = os.path.dirname(dst)
        # a running program can't delete itself: a short-lived command finishes the job after Nil exits
        subprocess.Popen(["cmd", "/c", f'timeout /t 3 /nobreak >nul & rmdir /s /q "{folder}" & rmdir /s /q "{paths.root()}"'],
                         creationflags=NO_WINDOW | 0x00000008)
    elif SYSTEM == "Darwin":
        shutil.rmtree(dst, ignore_errors=True)
    else:
        for p in (dst, "/usr/share/applications/nil.desktop", os.path.join(os.path.dirname(dst), "nil.png")):
            try:
                os.remove(p)
            except OSError:
                pass
