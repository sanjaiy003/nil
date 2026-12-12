"""Where Nil keeps its things, and making sure nobody else can tamper with them.

Nil runs with administrator (or root) rights, so anything it later reads and trusts (updates, the
boot image, helper tools, its signing key) must live somewhere ordinary users can't write.

  Windows  %ProgramData%\\Nil      By default Windows lets every user add files to ProgramData
                                  folders, so Nil resets the folder's permissions on every start:
                                  owned by Administrators, writable only by SYSTEM and Administrators,
                                  readable by users. The keys folder isn't readable by users at all.
  macOS    /Library/Application Support/Nil   owned by root, 755 (keys 700)
  Linux    /var/lib/nil                        owned by root, 755 (keys 700)

When Nil isn't running as admin/root (demo, tests) it uses a folder in the user's home instead.
"""
from __future__ import annotations

import logging
import os
import platform
import shutil
import stat
import subprocess
import tempfile

SYSTEM = platform.system()
NO_WINDOW = 0x08000000


def is_admin() -> bool:
    if SYSTEM == "Windows":
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def root() -> str:
    override = os.environ.get("NIL_DATA_DIR")
    if override:
        return override
    if SYSTEM == "Windows":
        return os.path.join(os.environ.get("PROGRAMDATA", tempfile.gettempdir()), "Nil")
    if is_admin():
        return "/Library/Application Support/Nil" if SYSTEM == "Darwin" else "/var/lib/nil"
    return os.path.join(os.path.expanduser("~"), ".nil")


def sub(*parts: str) -> str:
    return os.path.join(root(), *parts)


def keys() -> str:
    return sub("keys")


def real_home() -> str:
    """The signed-in person's home folder, even when Nil runs through sudo / pkexec."""
    if SYSTEM != "Windows" and is_admin():
        user = os.environ.get("SUDO_USER") or os.environ.get("PKEXEC_UID")
        if user:
            try:
                import pwd
                pw = pwd.getpwuid(int(user)) if user.isdigit() else pwd.getpwnam(user)
                return pw.pw_dir
            except Exception:
                pass
    return os.path.expanduser("~")


def documents(*parts: str) -> str:
    home = real_home()
    if SYSTEM == "Windows":
        try:
            import ctypes.wintypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)   # CSIDL_PERSONAL
            if buf.value:
                return os.path.join(buf.value, *parts)
        except Exception:
            pass
    docs = os.path.join(home, "Documents")
    return os.path.join(docs if os.path.isdir(docs) else home, *parts)


def give_to_user(path: str) -> None:
    """Files Nil makes for the person (certificates, reports) belong to them, not to root."""
    if SYSTEM == "Windows" or not is_admin():
        return
    uid = os.environ.get("SUDO_UID") or os.environ.get("PKEXEC_UID")
    gid = os.environ.get("SUDO_GID")
    if not uid:
        return
    try:
        for base, dirs, files in os.walk(path) if os.path.isdir(path) else [(os.path.dirname(path), [], [os.path.basename(path)])]:
            for n in [base] + [os.path.join(base, x) for x in dirs + files]:
                os.chown(n, int(uid), int(gid) if gid else -1)
    except OSError:
        pass


# --------------------------------------------------------------------------- locking the folder down
def _icacls(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["icacls", *args], capture_output=True, text=True, timeout=300, creationflags=NO_WINDOW)


def secure() -> bool:
    """Make Nil's data folder admin-only for writing. Safe to call on every start. Returns True if done."""
    if not is_admin() or os.environ.get("NIL_DATA_DIR"):
        os.makedirs(root(), exist_ok=True)
        return False
    r = root()
    os.makedirs(r, exist_ok=True)
    os.makedirs(keys(), exist_ok=True)
    try:
        if SYSTEM == "Windows":
            admins, system, users = "*S-1-5-32-544", "*S-1-5-18", "*S-1-5-32-545"
            _icacls(r, "/setowner", admins, "/T", "/C", "/Q")
            _icacls(r, "/inheritance:r", "/grant:r", f"{system}:(OI)(CI)F", f"{admins}:(OI)(CI)F",
                    f"{users}:(OI)(CI)RX", "/C", "/Q")
            # everything inside goes back to exactly what the folder hands down (drops anything a user added)
            _icacls(os.path.join(r, "*"), "/reset", "/T", "/C", "/Q")
            _icacls(keys(), "/inheritance:r", "/grant:r", f"{system}:(OI)(CI)F", f"{admins}:(OI)(CI)F", "/T", "/C", "/Q")
        else:
            for base, dirs, files in os.walk(r):
                for n in [base] + [os.path.join(base, f) for f in files]:
                    st = os.lstat(n)
                    if st.st_uid != 0:
                        os.lchown(n, 0, 0)
                    if not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o022:
                        os.chmod(n, st.st_mode & ~0o022)
            os.chmod(r, 0o755)
            os.chmod(keys(), 0o700)
        return True
    except Exception as e:
        logging.warning("couldn't lock down %s: %s", r, e)
        return False


def private_file(path: str) -> None:
    """Readable and writable by admin/root only."""
    if SYSTEM == "Windows":
        if is_admin():
            _icacls(path, "/inheritance:r", "/grant:r", "*S-1-5-18:F", "*S-1-5-32-544:F", "/C", "/Q")
    else:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def fresh_file(path: str):
    """Open a new file for writing, making sure nobody planted one at that name first."""
    for p in (path,):
        if os.path.lexists(p):
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
    return os.fdopen(fd, "wb")
