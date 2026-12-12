"""Nil — permanent data erasure for drives, pen drives, memory cards and phones.

    python main.py            real mode (asks for administrator on Windows)
    python main.py --demo     safe demo: fake devices backed by temp files
    python main.py --demo --serve   the demo interface in a normal browser (development)

The browser mode only runs the demo: a local web server that could wipe real drives would be
reachable by any website open in the same browser. Nil Boot uses the same server internally,
protected by a one-time token (see boot/boot_ui.py).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import secrets
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nil.api import Api, is_admin

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(BASE, "ui")
PUBLIC = {"info", "signature", "client_log", "drives", "health", "peek", "disk_layout", "disk_action", "set_kind", "start_wipe", "format_drive", "make_boot_drive", "boot_image", "boot_image_choose", "boot_image_download", "update_status", "restart_now",
          "import_certificates", "power", "phones", "start_fill", "reboot_recovery", "check_iphone",
          "finish_phone", "job", "cancel", "certificate", "open_certificates", "volumes", "start_free_space", "choose_paths", "start_shred", "start_check", "profile", "save_profile", "choose_logo", "history", "export_history", "open_file", "prefs", "set_prefs", "support_report", "install_status", "install_app"}


def _self_cmd() -> list[str]:
    """How to start this same copy of Nil again."""
    if getattr(sys, "frozen", False):
        return [os.environ.get("APPIMAGE") or sys.executable] + sys.argv[1:]
    return [sys.executable, os.path.abspath(__file__)] + sys.argv[1:]


def relaunch_as_admin() -> bool:
    """Erasing disks needs administrator (root) rights. Ask for them the way each system does,
    start a second copy with them, and let this one quit. Returns True if the other copy took over."""
    if is_admin() or os.environ.get("NIL_NO_ELEVATE"):
        return False
    system = platform.system()
    if system == "Windows":
        import ctypes
        cmd = _self_cmd()
        params = " ".join(f'"{a}"' for a in cmd[1:])
        return ctypes.windll.shell32.ShellExecuteW(None, "runas", cmd[0], params, None, 1) > 32
    import shlex
    import subprocess
    cmd = _self_cmd()
    if system == "Darwin":
        # the system's own password dialog; the root copy keeps the user's home so certificates land in their Documents
        line = "SUDO_USER=" + shlex.quote(os.environ.get("USER", "")) + " SUDO_UID=" + str(os.getuid()) + \
            " SUDO_GID=" + str(os.getgid()) + " " + " ".join(shlex.quote(c) for c in cmd) + " >/dev/null 2>&1 &"
        script = f'do shell script "{line.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}" with administrator privileges'
        r = subprocess.run(["osascript", "-e", script], capture_output=True)
        return r.returncode == 0
    # Linux: pkexec shows the desktop's password dialog. Graphical apps running as root need the display handed over.
    import shutil
    if not shutil.which("pkexec"):
        return False
    if os.environ.get("DISPLAY") and shutil.which("xhost"):
        subprocess.run(["xhost", "+SI:localuser:root"], capture_output=True)
    keep = {k: os.environ[k] for k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "APPIMAGE", "LANG")
            if os.environ.get(k)}
    keep.update(SUDO_USER=os.environ.get("USER", ""), SUDO_UID=str(os.getuid()), SUDO_GID=str(os.getgid()),
                GDK_BACKEND="x11" if os.environ.get("DISPLAY") else "wayland")
    subprocess.Popen(["pkexec", "env"] + [f"{k}={v}" for k, v in keep.items()] + cmd, start_new_session=True)
    return True


def make_server(api: Api, port: int, token: str | None) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _local(self) -> bool:
            # Blocks DNS-rebinding: only requests addressed to this machine by IP are served.
            return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

        def do_GET(self):
            if not self._local():
                return self._send(403, b"forbidden", "text/plain")
            path = self.path.split("?")[0]
            path = "/index.html" if path == "/" else path
            file = os.path.realpath(os.path.join(UI, path.lstrip("/")))
            if os.path.commonpath([file, os.path.realpath(UI)]) != os.path.realpath(UI) or not os.path.isfile(file):
                return self._send(404, b"not found", "text/plain")
            ctype = {"html": "text/html", "css": "text/css", "js": "application/javascript", "woff2": "font/woff2",
                     "svg": "image/svg+xml"}.get(file.rsplit(".", 1)[-1], "application/octet-stream")
            with open(file, "rb") as f:
                body = f.read()
            if file.endswith("index.html"):   # tells the interface to talk to this server, not the desktop bridge
                body = body.replace(b"<head>", b'<head>\n<meta name="nil-mode" content="http">', 1)
            self._send(200, body, ctype + ("; charset=utf-8" if ctype.startswith(("text", "application/j")) else ""))

        def do_POST(self):
            name = self.path.removeprefix("/api/")
            if not self._local() or self.headers.get("Content-Type") != "application/json":
                return self._send(403, b"{}", "application/json")   # forces a CORS preflight for other sites
            if token and not secrets.compare_digest(self.headers.get("X-Nil-Token", ""), token):
                return self._send(403, b"{}", "application/json")
            if name not in PUBLIC:
                return self._send(404, b"{}", "application/json")
            args = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"[]")
            result = getattr(api, name)(*args)
            self._send(200, json.dumps(result).encode(), "application/json")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--serve", type=int, nargs="?", const=8765)
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args()
    if args.uninstall:
        if relaunch_as_admin():
            return
        from nil import installer
        installer.uninstall()
        return
    if args.demo:      # the demo never touches the real data folder
        os.environ.setdefault("NIL_DATA_DIR", os.path.join(tempfile.gettempdir(), "nil-demo-data"))

    if args.serve:
        if not args.demo:
            sys.exit("Browser mode only runs the demo. Use: python main.py --demo --serve")
        print(f"Nil demo interface: http://127.0.0.1:{args.serve}")
        return make_server(Api(demo=True), args.serve, None).serve_forever()

    if not args.demo and relaunch_as_admin():
        return  # the elevated copy takes over
    if not args.demo and not is_admin() and platform.system() != "Windows":
        print("Nil needs administrator rights to erase drives. Run it with sudo, or allow the password prompt.")

    if not args.demo:
        from nil import paths, syspkgs
        paths.secure()    # before anything is read from Nil's data folder: only admins may change it
        syspkgs.ensure_webkit()      # Linux: what draws Nil's window
    import webview
    api = Api(demo=args.demo)
    if not args.demo:
        from nil import update
        from nil.api import VERSION
        update.start_background(VERSION, api.busy)    # new versions of Nil, its helper tools and Nil Boot
        syspkgs.keep_up_to_date()                     # Linux: smartctl, iPhone tools etc. from the system's packages
        syspkgs.mac_fallback()                        # Mac: Homebrew, only if a built-in helper is missing
    window = webview.create_window("Nil" + (" — demo" if args.demo else ""), os.path.join(UI, "index.html"),
                                   js_api=api, width=1200, height=800, min_size=(980, 640), background_color="#eef0ec")

    def on_closing():
        if api.busy():
            return window.create_confirmation_dialog(
                "A wipe is still running", "If you close Nil now, the drive is left partly wiped and must not be "
                "treated as clean. Close anyway?")
        return True

    api._window = window      # private: pywebview would try to expose a public attribute to the page
    window.events.closing += on_closing
    window.events.loaded += lambda: start_device_watcher(api, window)
    icon = os.path.join(os.path.dirname(UI), "assets", "nil.ico" if platform.system() == "Windows" else "nil.png")
    webview.start(icon=icon if os.path.exists(icon) else None)


def start_device_watcher(api: Api, window) -> None:
    """Watch for drives and phones being plugged in or removed, here in the engine, and tell the
    interface. (A timer inside the interface depends on the page's bridge being ready; this doesn't.)"""
    import logging
    import threading
    import time
    from nil import watch

    if getattr(api, "_watcher", None):
        return

    def loop():
        last, beat = None, 0.0
        while True:
            try:
                sig, count = watch.state(api.demo, phones=not api.boot)
                if last is not None and sig != last:
                    logging.info("devices changed: %s -> %s (%s disks)", last, sig, count)
                    window.evaluate_js(f"window.nilDevicesChanged && window.nilDevicesChanged({count if count is not None else 'null'})")
                last = sig
                if time.time() - beat > 60:
                    logging.info("device watcher alive: %s", sig)
                    beat = time.time()
            except Exception:
                logging.exception("device watcher")
            time.sleep(1.5)

    api._watcher = threading.Thread(target=loop, daemon=True)
    api._watcher.start()


if __name__ == "__main__":
    main()
