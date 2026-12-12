"""Nil Boot launcher: runs inside the bootable pen drive, full screen under the cage kiosk.

1. Gives the stick a small NILCERTS partition (first boot only) so certificates and the signing key
   survive and can be carried back to a Windows PC.
2. Starts Nil's engine on a local port, protected by a one-time token.
3. Shows the interface in a full-screen WebKit window.
"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import threading
import time

sys.path.insert(0, "/opt/nil")
os.environ["NIL_BOOT"] = "1"

from main import make_server          # noqa: E402
from nil import devices               # noqa: E402
from nil.api import Api               # noqa: E402

CERTS = "/media/nil-certs"


def sh(*cmd, check=False, timeout=60):
    return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout, check=check)


def setup_cert_partition() -> str:
    """Find or create the NILCERTS partition on the stick Nil Boot started from, and mount it."""
    os.makedirs(CERTS, exist_ok=True)
    r = sh("blkid", "-L", "NILCERTS")
    part = r.stdout.strip()
    if not part:
        import json as _json
        sticks = devices.nil_stick_names(_json.loads(sh("lsblk", "-J", "-o", "NAME,LABEL,TYPE").stdout or "{}"))
        if len(sticks) != 1:
            return "Certificates are kept in memory only (couldn't identify the boot pen drive)."
        disk = "/dev/" + next(iter(sticks))
        # The whole system was copied to memory (boot option "toram"), so the stick can be changed safely.
        sh("umount", "-l", "/cdrom")
        sh("sfdisk", "--relocate", "gpt-bak-std", disk)   # the image's backup table sits mid-stick; move it to the end
        add = subprocess.run(["sfdisk", "--append", "--no-reread", disk], input="type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n",
                             capture_output=True, text=True, timeout=60)
        if add.returncode != 0:
            return "Certificates are kept in memory only (no free space on the pen drive)."
        sh("partx", "-u", disk)
        time.sleep(2)
        parts = sh("lsblk", "-nrpo", "NAME,TYPE", disk).stdout.split("\n")
        names = [p.split()[0] for p in parts if p.strip().endswith("part")]
        if not names:
            return "Certificates are kept in memory only."
        part = names[-1]
        mk = sh("mkfs.vfat", "-F", "32", "-n", "NILCERTS", part, timeout=120)
        if mk.returncode != 0:
            return "Certificates are kept in memory only (couldn't format the space)."
    sh("mount", "-o", "rw,uid=0,gid=0,umask=022", part, CERTS)
    if os.path.ismount(CERTS):
        os.makedirs(os.path.join(CERTS, "certificates"), exist_ok=True)
        return "Certificates are saved on this pen drive (NILCERTS). Plug it into your PC and use Import in Nil."
    os.rmdir(CERTS) if not os.listdir(CERTS) else None
    return "Certificates are kept in memory only."


def main():
    note = setup_cert_partition()
    token = secrets.token_urlsafe(24)
    api = Api(demo=False, boot=True)
    api.boot_note = note
    server = make_server(api, 0, token)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gtk, WebKit2

    win = Gtk.Window(title="Nil")
    win.connect("destroy", Gtk.main_quit)
    view = WebKit2.WebView()
    settings = view.get_settings()
    settings.set_enable_developer_extras(False)
    settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    view.load_uri(f"http://127.0.0.1:{port}/#token={token}")
    win.add(view)
    win.fullscreen()
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
