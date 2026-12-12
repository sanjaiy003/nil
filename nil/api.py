"""The bridge the interface talks to. Every public method returns plain JSON-able data and never
raises: errors come back as {"error": "..."} so the interface can always show them."""
from __future__ import annotations

import functools
import json
import logging
import os
import platform
import secrets
import shutil
import subprocess
import tempfile
import threading
import time

from . import (bootmaker, certificate, devices, diskmgmt, files, fmt, health, inspect_drive, installer, log, paths,
               phone, sign, tools, update, watch, winprep)
from .wipe import CONTEXT, METHODS, Job, confirm_code, plan_for, run_job

SYSTEM = platform.system()
VERSION = "0.5.0"


from .paths import is_admin  # noqa: E402


def safe(fn):
    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:  # never let an exception vanish inside the JS bridge
            logging.exception("api %s failed", fn.__name__)
            return {"error": str(e) or e.__class__.__name__}
    return wrapper


class Api:
    def __init__(self, demo: bool, boot: bool = False):
        self.demo = demo
        self.boot = boot or (not demo and devices.is_live())
        self._devices: dict[str, dict] = {}
        self._phones: dict[str, dict] = {}
        self._jobs: dict[str, Job] = {}
        self._kinds: dict[str, str] = {}      # user's choice of type, by stable device id
        self._health: dict[str, dict] = {}
        self._caps: dict[str, dict] = {}
        self._lock = threading.Lock()
        self.context = "windows" if demo else CONTEXT     # the demo behaves like the Windows app
        self._demo_vols: dict[str, list] = {}              # demo: what's on a drive after wiping/formatting
        self._disks = diskmgmt.DemoDisks()
        log.setup(self.boot)
        if demo:
            devices.reset_demo()
        if not demo:
            restored = winprep.restore_offline_disks()
            if restored:
                logging.info("Brought disks back online after an interrupted wipe: %s", restored)

    # ------------------------------------------------------------------ info
    @safe
    def info(self):
        return {"demo": self.demo, "boot": self.boot, "admin": is_admin() or self.demo, "os": SYSTEM,
                "version": VERSION, "busy": self.busy(), "image": bootmaker.image_info(self.demo),
                "certs_folder": certificate.folder(), "boot_note": getattr(self, "boot_note", "")}

    def client_log(self, message: str):
        logging.warning("interface: %s", str(message)[:2000])
        return {"ok": True}

    @safe
    def signature(self):
        """Cheap fingerprint of connected drives and phones; the interface polls it to auto-refresh."""
        sig, count = watch.state(self.demo, phones=not self.boot)
        if not hasattr(self, "_last_sig"):
            logging.info("device watcher running: %s (%s disks)", sig, count)
        if sig != getattr(self, "_last_sig", sig):
            logging.info("devices changed: %s -> %s", self._last_sig, sig)
        self._last_sig = sig
        return {"sig": sig, "disks": count}

    def busy(self) -> bool:
        return any(j.state == "running" for j in self._jobs.values())

    def _running_on(self, device_id: str) -> Job | None:
        return next((j for j in self._jobs.values() if j.device["id"] == device_id and j.state == "running"), None)

    # ------------------------------------------------------------------ drives
    def _decorate(self, d: dict) -> dict:
        chosen = self._kinds.get(d["id"])
        if chosen:
            d["kind"], d["chosen_by_user"] = chosen, True
        d["kind_label"] = devices.label(d["kind"])
        d["detected_label"] = devices.label(d.get("detected_kind"))
        return d

    def _caps_for(self, d: dict) -> dict:
        if d["demo"] or self.context != "linux" or d.get("bus") in ("USB", "SD"):
            return {}
        if d["id"] not in self._caps:
            from . import linux_disk
            try:      # a Linux desktop may not have nvme-cli / hdparm: then Nil simply overwrites
                self._caps[d["id"]] = (linux_disk.nvme_caps(d["path"]) if d["kind"] == "nvme"
                                       else linux_disk.ata_info(d["path"]) if d["kind"] in ("hdd", "ssd") else {})
            except Exception as e:
                logging.info("firmware erase check unavailable for %s: %s", d["path"], e)
                self._caps[d["id"]] = {}
        return self._caps[d["id"]]

    @safe
    def drives(self):
        try:
            found = devices.list_devices(self.demo)
        except Exception as e:
            logging.exception("drive scan failed")
            return {"error": str(e), "drives": []}
        if not self.demo:
            logging.info("drive scan: %d drives (%s)", len(found), ", ".join(d["name"] for d in found))
        out = []
        for d in found:
            self._decorate(d)
            if d["id"] in self._demo_vols:
                d["volumes"] = self._demo_vols[d["id"]]
            self._devices[d["id"]] = d
            job = self._running_on(d["id"])
            plan = plan_for(d, self.context, self._caps_for(d), self._health.get(d["id"])) if d["kind"] else None
            out.append({**d, "plan": plan, "confirm": confirm_code(d), "health": self._health.get(d["id"]),
                        "busy": bool(job), "progress": round(100 * job.done / job.total) if job and job.total else None,
                        "boot_ok": bootmaker.suitable(d, self.demo) == ""})
        return {"drives": out}

    @safe
    def health(self, device_id: str):
        d = self._devices.get(device_id)
        if not d:
            return {"error": "That drive is no longer connected. Refresh and try again."}
        self._health[device_id] = health.read(d)
        return self._health[device_id]

    # ------------------------------------------------------------------ partitions
    def _layout(self, d: dict) -> dict:
        if self.demo and d["id"] in self._demo_vols:
            d = dict(d, volumes=self._demo_vols[d["id"]])
        return diskmgmt.decorate(diskmgmt.layout(d, self._disks), d, devices.GUARD_LETTERS)

    @safe
    def disk_layout(self, device_id: str):
        d = self._devices.get(device_id)
        if not d:
            return {"error": "That drive is no longer connected. Refresh and try again."}
        if self._running_on(device_id):
            return {"error": "This drive is being worked on. Wait until it finishes."}
        return self._layout(d)

    @safe
    def disk_action(self, device_id: str, action: str, args: dict | None = None, typed: str = ""):
        """Create, format, shrink, extend, delete, rename or re-letter a partition, or set up a blank disk."""
        args = args or {}
        d = self._fresh(device_id)
        if isinstance(d, str):
            return {"error": d}
        if not (self.demo or is_admin()):
            return {"error": "Nil needs to run as administrator to change partitions."}
        if self._running_on(device_id):
            return {"error": "This drive is being worked on. Wait until it finishes."}
        try:
            diskmgmt.validate(self._layout(d), action, args, typed)
            message = diskmgmt.act(d, action, args, self._disks)
        except diskmgmt.DiskError as e:
            return {"error": str(e)}
        logging.info("partition %s on %s %s: %s", action, d["model"], d["serial"], message)
        if self.demo:
            self._demo_vols[device_id] = self._disks.volumes(device_id) or []
        self.drives()
        self.peeks_stale = True
        d = self._devices.get(device_id) or d
        return {"ok": True, "message": message, "layout": self._layout(d)}

    @safe
    def peek(self, device_id: str):
        """Where data actually is on the drive, for the map. Reads only; changes nothing."""
        d = self._devices.get(device_id)
        if not d:
            return {"error": "That drive is no longer connected."}
        if self._running_on(device_id):
            return {"error": "busy"}
        from .wipe import peek
        return {"cells": peek(d["path"], d["size"])}

    @safe
    def set_kind(self, device_id: str, kind: str | None):
        """User confirms or corrects the storage type. None goes back to what Nil detected."""
        if kind and kind not in devices.KIND_LABEL:
            return {"error": "Unknown storage type"}
        if kind:
            self._kinds[device_id] = kind
        else:
            self._kinds.pop(device_id, None)
        self._caps.pop(device_id, None)
        return {"ok": True}

    def _fresh(self, device_id: str) -> dict | str:
        """Look the drive up again right now. Disk numbers move when things are re-plugged; Nil must
        never write to a different drive than the one the user confirmed."""
        before = self._devices.get(device_id)
        if not before:
            return "That drive is no longer connected. Refresh and try again."
        now = devices.find(device_id, self.demo)
        if not now:
            return "That drive was unplugged or changed. Refresh and check you've picked the right one."
        for key in ("serial", "model", "size", "path"):
            if now.get(key) != before.get(key):
                return "The drive list changed since you picked this drive. Refresh and check again."
        self._decorate(now)
        self._devices[device_id] = now
        return now

    @safe
    def start_wipe(self, device_id: str, method: str, typed: str, verify: str | None = None,
                   smart: bool | None = None, format_as: str | None = None):
        d = self._fresh(device_id)
        if isinstance(d, str):
            return {"error": d}
        if not d.get("kind"):
            return {"error": "Choose what kind of drive this is first."}
        if d["protected"]:
            return {"error": f"Nil will never wipe this drive. {d['protected']}."}
        plan = plan_for(d, self.context, self._caps_for(d), self._health.get(device_id))
        if method not in [m["id"] for m in plan["methods"]]:
            return {"error": "That method doesn't apply to this drive."}
        if (typed or "").strip().upper() != confirm_code(d):
            return {"error": f"Type {confirm_code(d)} to confirm."}
        if not (self.demo or is_admin()):
            return {"error": "Nil needs to run as administrator to wipe drives."}
        with self._lock:
            if self._running_on(device_id):
                return {"error": "This drive is already being worked on."}
            job = Job(device=dict(d), method=method, context=self.context,
                      verify=verify if verify in ("full", "quick") else plan["verify_default"],
                      smart=plan["smart_default"] if smart is None else bool(smart),
                      auto_format=(fmt.suggest(d) if format_as is None else
                                   format_as if format_as in fmt.FILESYSTEMS else ""),
                      format_label="USB" if d.get("removable") else "DATA")   # never the old owner's label
            job.caps = self._caps_for(d)
            job.health = self._health.get(device_id)
            if d.get("kind") == "hdd" and self.context != "linux":
                job.notes.append("Erased from the operating system, which can't see a hidden area (HPA) some computer "
                                 "makers reserve at the end of a hard disk. Nil Boot erases that area too.")
            self._jobs[job.id] = job
        logging.info("wipe start %s %s %s method=%s", d["model"], d["serial"], d["path"], method)
        self._start(job, run_job)
        return {"job": job.id}

    def _start(self, job: Job, target, *args):
        def runner():
            winprep.keep_awake(True)
            try:
                target(job, *args)
                if self.demo and job.state == "done" and job.method != "fill":
                    letter = next((v["letter"] for v in job.device.get("volumes", []) if v.get("letter")), "")
                    self._demo_vols[job.device["id"]] = (
                        [{"letter": "", "label": "NILBOOT", "fs": "ISO 9660", "size": 950_000_000, "used": 950_000_000}]
                        if job.method == "make_boot" else
                        [{"letter": letter, "label": job.format_label.upper()[:11], "fs": job.auto_format,
                          "size": job.device.get("display_size") or job.device["size"], "used": 0}]
                        if job.formatted else [])
                if self.demo:
                    self._disks.tables.pop(job.device["id"], None)
            finally:
                logging.info("job %s %s grade=%s error=%s", job.id, job.state, job.grade, job.error)
                if not self.busy():
                    winprep.keep_awake(False)
        threading.Thread(target=runner, daemon=True).start()

    @safe
    def format_drive(self, job_id: str, fs: str, label: str):
        j = self._jobs.get(job_id)
        if not j or j.state != "done":
            return {"error": "Format is only offered after a finished wipe."}
        d = self._fresh(j.device["id"])
        if isinstance(d, str):
            return {"error": d}
        j.formatted = fmt.format_drive(d, fs, label)
        if self.demo:
            letter = next((v["letter"] for v in devices.find(d["id"], True)["volumes"] if v.get("letter")), "")
            self._demo_vols[d["id"]] = [{"letter": letter, "label": (label or "USB").upper()[:11], "fs": fs,
                                         "size": d.get("display_size") or d["size"], "used": 0}]
        logging.info("formatted %s: %s", d["serial"], j.formatted)
        return {"ok": True, "message": j.formatted}

    # ------------------------------------------------------------------ boot pen drive
    @safe
    def make_boot_drive(self, device_id: str, typed: str):
        d = self._fresh(device_id)
        if isinstance(d, str):
            return {"error": d}
        why = bootmaker.suitable(d, self.demo)
        if why:
            return {"error": why}
        info = bootmaker.image_info(self.demo)
        if not info["available"]:
            return {"error": "Nil Boot isn't on this PC yet. Add it above first."}
        if (typed or "").strip().upper() != confirm_code(d):
            return {"error": f"Type {confirm_code(d)} to confirm."}
        if not (self.demo or is_admin()):
            return {"error": "Nil needs to run as administrator to write the pen drive."}
        with self._lock:
            if self._running_on(device_id):
                return {"error": "This drive is already being worked on."}
            job = Job(device=dict(d), method="make_boot", context=self.context)
            self._jobs[job.id] = job
        self._start(job, bootmaker.run_make, info.get("path"))
        return {"job": job.id}

    # ------------------------------------------------------------------ boot image (kept inside Nil)
    def _image_job(self, target, *args) -> dict:
        if self._running_on("boot-image"):
            return {"error": "Nil is already working on the boot image."}
        job = Job(device={"id": "boot-image", "name": "Nil Boot image", "demo": self.demo, "model": "", "serial": "",
                          "size": 0}, method="boot_image", context=self.context)
        self._jobs[job.id] = job
        self._start(job, target, *args)
        return {"job": job.id}

    @safe
    def boot_image(self):
        """Where the boot image stands, called when the Laptop tab opens. Nil gets the image itself:
        it downloads it (or a newer one) from Nil's release page; nobody has to find or copy an ISO."""
        info = bootmaker.image_info(self.demo)
        if self.demo or self.boot:
            return info
        if bootmaker.parts() and not self._running_on("boot-image"):     # an image delivered in pieces
            info["job"] = self._image_job(bootmaker.run_assemble).get("job")
            return info
        if self._running_on("boot-image"):
            info["job"] = self._running_on("boot-image").id
            return info
        try:
            job = bootmaker.ensure_image()
        except Exception as e:
            logging.info("boot image: release page not reachable: %s", e)
            job = None
            info["offline"] = True
        if job is not None:
            self._jobs[job.id] = job
            info["job"] = job.id
        elif not info["available"]:
            info["unpublished"] = bool(update.state.get("unpublished"))
            info["offline"] = info.get("offline") or not update.state.get("unpublished")
        return info

    @safe
    def boot_image_choose(self):
        """Let the user pick a nil-boot.iso they already have; Nil copies and checks it."""
        window = getattr(self, "_window", None)
        if window is None:
            return {"error": "Choosing a file only works in the Nil app."}
        import webview
        picked = window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                                           file_types=("Nil Boot image (*.iso)", "All files (*.*)"))
        if not picked:
            return {"cancelled": True}
        return self._image_job(bootmaker.run_import, picked[0] if isinstance(picked, (list, tuple)) else picked)

    @safe
    def boot_image_download(self):
        """Try again now (after being offline)."""
        return self.boot_image()

    # ------------------------------------------------------------------ updates
    @safe
    def update_status(self):
        st = {k: v for k, v in update.state.items() if k != "boot_job"}
        return {**st, "version": VERSION, "auto": SYSTEM == "Windows" and not self.demo and not self.boot}

    @safe
    def restart_now(self):
        """Start the freshly installed Nil and close this one."""
        if self.busy():
            return {"error": "Wait until the erase finishes."}
        import sys
        if not update.state.get("installed") or not getattr(sys, "frozen", False):
            return {"error": "No new version is waiting."}
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        subprocess.Popen([sys.executable], env=env, close_fds=True)
        w = getattr(self, "_window", None)
        if w is not None:
            threading.Timer(0.5, w.destroy).start()
        return {"ok": True}

    @safe
    def import_certificates(self):
        r = bootmaker.import_certificates(certificate.folder(), self.demo)
        r["folder"] = certificate.folder()
        return r

    @safe
    def power(self, action: str):
        if not self.boot:
            return {"error": "Only available on the Nil boot pen drive."}
        if self.busy():
            return {"error": "A wipe is still running."}
        subprocess.Popen(["systemctl", "poweroff" if action == "off" else "reboot"])
        return {"ok": True}

    # ------------------------------------------------------------------ phones
    @safe
    def phones(self):
        if self.boot:
            return {"phones": [], "tools": {}}
        out = []
        for p in phone.list_phones(self.demo):
            try:
                p = phone.inspect(p)
            except Exception as e:
                p = {**p, "needs": str(e)}
            p["locks"] = phone.locking_accounts(p.get("accounts"))
            self._phones[p["id"]] = p
            out.append({**p, "plan": None if p.get("needs") else phone.plan(p)})
        st = tools.status() if not self.demo else {k: {"ready": True} for k in tools.PROVIDES}
        apple = {"ready": True}
        if not self.demo and SYSTEM == "Windows" and tools.iphone_plugged_in():
            apple = tools.ensure_apple_service()
        return {"phones": out, "tools": {"adb": st["android"]["ready"], "ios": st["iphone"]["ready"],
                                         "android": st["android"], "iphone": st["iphone"], "apple": apple}}

    @safe
    def start_fill(self, phone_id: str):
        p = self._phones.get(phone_id)
        if not p:
            return {"error": "Phone disconnected. Refresh and try again."}
        job = Job(device=dict(p, kind="phone"), method="fill")
        self._jobs[job.id] = job
        self._start(job, phone.run_fill)
        return {"job": job.id}

    @safe
    def reboot_recovery(self, phone_id: str):
        phone.reboot_to_recovery(self._phones[phone_id])
        return {"ok": True}

    @safe
    def check_iphone(self, phone_id: str):
        p = self._phones.get(phone_id)
        if not p:
            return {"error": "Connect the iPhone and press Refresh first."}
        return {"erased": phone.iphone_erased(p)}

    @safe
    def finish_phone(self, phone_id: str, fill_job_id: str | None = None, iphone_checked: bool = False):
        """User has completed every step; record the outcome for a certificate."""
        p = self._phones.get(phone_id)
        if not p:
            return {"error": "Unknown phone"}
        pl = phone.plan(p)
        job = Job(device=dict(p, kind="phone", kind_label="Phone"), method="reset")
        fill = self._jobs.get(fill_job_id or "")
        if fill:
            job.started = fill.started
        if p["platform"] == "ios":
            job.grade = "VERIFIED" if iphone_checked and phone.iphone_erased(p) else phone.CONFIRMED
            job.verify_summary = ("The iPhone reported it is back at the Hello screen (not activated)."
                                  if job.grade == "VERIFIED" else "Erase confirmed by the owner.")
        else:
            job.grade = pl["grade"]
            job.verify_summary = (f"Storage encryption: {p.get('encryption_type')}. Reset confirmed by the owner."
                                  if p.get("encrypted") else (fill.verify_summary if fill and fill.state == "done"
                                                              else "Free space was not overwritten."))
            if not p.get("encrypted") and not (fill and fill.state == "done"):
                job.grade = "FAILED"
        job.method_used, job.state, job.finished = "reset", "done", time.time()
        job.notes.append(pl["why"])
        self._jobs[job.id] = job
        return {"job": job.id}

    # ------------------------------------------------------------------ jobs
    @safe
    def job(self, job_id: str):
        j = self._jobs.get(job_id)
        if not j:
            return {"error": "Unknown job"}
        snap = j.snapshot()
        snap["method_title"] = {"reset": "Guided factory reset", "fill": "Free-space overwrite",
                                "make_boot": "Nil Boot pen drive", "free_space": "Free space overwrite (files kept)",
                                "shred": "File shredding", "check": "Drive check (read only)"}.get(j.method, snap["method_title"])
        if j.method in ("free_space", "shred"):
            snap["standard"] = ""
        if j.method == "reset":
            snap["standard"] = ""
        return snap

    @safe
    def cancel(self, job_id: str):
        j = self._jobs.get(job_id)
        if not j:
            return {"error": "Unknown job"}
        if not j.cancellable:
            return {"error": "The drive's firmware is erasing and can't be interrupted. Don't unplug it; "
                             "it usually takes a few minutes."}
        j._cancel.set()
        return {"ok": True}

    @safe
    def certificate(self, job_id: str, meta: dict | None = None):
        snap = self.job(job_id)
        if "id" not in snap:
            return snap
        meta = {k: str(v)[:120] for k, v in (meta or {}).items() if k in ("customer", "asset_tag", "technician")}
        path = certificate.save(snap, meta)
        if not self.boot:
            self._open_path(path)
        return {"path": path}

    # ------------------------------------------------------------------ files: free space and shredding
    def _all_volumes(self) -> list[dict]:
        out = []
        for d in self._devices.values() or []:
            for v in d.get("volumes") or []:
                mount = v.get("mount") or (v["letter"] + ":\\" if v.get("letter") else None)
                if not mount:
                    continue
                out.append({"id": f"{d['id']}:{mount}", "mount": mount, "letter": v.get("letter"), "label": v.get("label"),
                            "fs": v.get("fs"), "size": v.get("size"), "used": v.get("used"), "drive": d["name"],
                            "kind": d.get("kind"), "system": bool(d.get("protected")), "demo": d.get("demo")})
        return out

    @safe
    def volumes(self):
        if not self._devices:
            self.drives()
        return {"volumes": self._all_volumes()}

    @safe
    def start_free_space(self, volume_id: str):
        v = next((x for x in self._all_volumes() if x["id"] == volume_id), None)
        if not v:
            return {"error": "That partition isn't there any more. Refresh and try again."}
        if any(j.state == "running" and j.method == "free_space" and j.device.get("mount") == v["mount"] for j in self._jobs.values()):
            return {"error": "Nil is already clearing that partition."}
        if self.demo:
            folder = os.path.join(tempfile.gettempdir(), "nil-demo-volume")
            os.makedirs(folder, exist_ok=True)
            mount, reserve = folder, max(0, shutil.disk_usage(folder).free - 64 * 1024 * 1024)
        else:
            mount, reserve = v["mount"], 0
        job = Job(device={"id": volume_id, "name": f"{v.get('letter') + ': ' if v.get('letter') else ''}{v.get('label') or v['drive']}",
                          "model": v["drive"], "serial": "", "size": v.get("size"), "kind": v.get("kind"),
                          "kind_label": "Free space of a partition", "demo": self.demo, "mount": v["mount"]},
                  method="free_space", context=self.context)
        self._jobs[job.id] = job
        self._start(job, files.run_free_space, mount, reserve)
        return {"job": job.id}

    @safe
    def choose_paths(self, folder: bool = False):
        """Open the system's file picker. Returns the chosen paths and what shredding them would do."""
        w = getattr(self, "_window", None)
        if w is None:
            return {"error": "Choosing files only works in the Nil app."}
        import webview
        kind = webview.FOLDER_DIALOG if folder else webview.OPEN_DIALOG
        picked = w.create_file_dialog(kind, allow_multiple=not folder) or []
        picked = [picked] if isinstance(picked, str) else list(picked)
        plan = files.plan_shred(picked)
        return {"paths": picked, "count": len(plan["files"]), "bytes": plan["bytes"], "refused": plan["refused"]}

    @safe
    def start_shred(self, paths: list, typed: str):
        if (typed or "").strip().upper() != "SHRED":
            return {"error": "Type SHRED to confirm."}
        if self.demo:
            return {"error": "The demo doesn't shred real files."}
        plan = files.plan_shred([str(p) for p in paths])
        if not plan["files"]:
            return {"error": plan["refused"][0]["why"] if plan["refused"] else "Nothing to shred."}
        job = Job(device={"id": "shred-" + secrets.token_hex(3), "name": f"{len(plan['files']):,} files",
                          "model": "", "serial": "", "size": plan["bytes"], "kind": "files", "kind_label": "Files",
                          "demo": False}, method="shred", context=self.context)
        self._jobs[job.id] = job
        self._start(job, files.run_shred, [str(p) for p in paths])
        return {"job": job.id, "refused": plan["refused"]}

    # ------------------------------------------------------------------ check a drive (read only)
    @safe
    def start_check(self, device_id: str, mode: str = "quick"):
        d = self._fresh(device_id)
        if isinstance(d, str):
            return {"error": d}
        if self._running_on(device_id):
            return {"error": "This drive is being worked on. Wait until it finishes."}
        job = Job(device=dict(d), method="check", context=self.context)
        self._jobs[job.id] = job
        self._start(job, inspect_drive.run_check, "full" if mode == "full" else "quick")
        return {"job": job.id}

    # ------------------------------------------------------------------ shop profile, history, settings
    @safe
    def profile(self):
        p = certificate.load_profile()
        return {**p, "code": sign.my_fingerprint()}

    @safe
    def save_profile(self, p: dict):
        try:
            certificate.save_profile(p or {})
        except ValueError as e:
            return {"error": str(e)}
        return {"ok": True}

    @safe
    def choose_logo(self):
        w = getattr(self, "_window", None)
        if w is None:
            return {"error": "Choosing a picture only works in the Nil app."}
        import base64
        import webview
        picked = w.create_file_dialog(webview.OPEN_DIALOG, file_types=("Pictures (*.png;*.jpg;*.jpeg;*.webp)",))
        if not picked:
            return {"cancelled": True}
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        if os.path.getsize(path) > 140_000:
            return {"error": "Pick a picture smaller than 140 KB (a small logo prints best)."}
        ext = os.path.splitext(path)[1].lower().lstrip(".").replace("jpg", "jpeg")
        if ext not in ("png", "jpeg", "webp"):
            return {"error": "Pick a PNG, JPEG or WebP picture."}
        return {"logo": f"data:image/{ext};base64," + base64.b64encode(open(path, "rb").read()).decode()}

    @safe
    def history(self):
        return {"items": certificate.history(), "folder": certificate.folder(), "code": sign.my_fingerprint()}

    @safe
    def export_history(self):
        rows = certificate.history()
        out = os.path.join(certificate.folder(), f"Nil history {time.strftime('%Y-%m-%d')}.csv")
        os.makedirs(certificate.folder(), exist_ok=True)
        with open(out, "w", encoding="utf-8-sig", newline="") as f:
            f.write(certificate.history_csv(rows))
        paths.give_to_user(out)
        self._reveal(out)
        return {"path": out, "count": len(rows)}

    @safe
    def open_file(self, path: str):
        """Open a certificate from the history list (only files inside the certificates folder)."""
        folder = os.path.realpath(certificate.folder())
        p = os.path.realpath(path)
        if os.path.commonpath([p, folder]) != folder or not p.endswith(".html") or not os.path.isfile(p):
            return {"error": "That isn't one of Nil's certificates."}
        self._open_path(p)
        return {"ok": True}

    def _open_path(self, p: str) -> None:
        if os.environ.get("NIL_NO_OPEN"):          # tests and builds: never pop windows on the builder's screen
            return
        try:
            if SYSTEM == "Windows":
                os.startfile(p)  # type: ignore[attr-defined]
            elif SYSTEM == "Darwin":
                subprocess.Popen(["open", p])
            else:
                subprocess.Popen(["xdg-open", p])
        except Exception:
            pass

    def _reveal(self, p: str) -> None:
        try:
            if SYSTEM == "Windows":
                subprocess.Popen(["explorer", "/select,", p])
            elif SYSTEM == "Darwin":
                subprocess.Popen(["open", "-R", p])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(p)])
        except Exception:
            pass

    @safe
    def prefs(self):
        try:
            return json.load(open(paths.sub("prefs.json")))
        except (OSError, ValueError):
            return {"theme": "system"}

    @safe
    def set_prefs(self, p: dict):
        cur = self.prefs()
        cur.update({k: v for k, v in (p or {}).items() if k == "theme" and isinstance(v, str) and len(v) < 12})
        os.makedirs(paths.root(), exist_ok=True)
        with open(paths.sub("prefs.json"), "w") as f:
            json.dump(cur, f)
        return cur

    @safe
    def support_report(self):
        """A zip of Nil's logs and basic system facts for support. No certificates, keys or file contents."""
        import zipfile
        out = paths.documents(f"Nil support report {time.strftime('%Y-%m-%d %H%M')}.zip")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        facts = {"version": VERSION, "os": platform.platform(), "python": platform.python_version(), "admin": is_admin(),
                 "demo": self.demo, "boot": self.boot, "tools": tools.status(), "update": self.update_status(),
                 "drives": [{k: d.get(k) for k in ("name", "model", "kind", "bus", "size", "protected", "removable")}
                            for d in self._devices.values()],
                 "jobs": [{k: j.snapshot().get(k) for k in ("method", "state", "grade", "error", "phase")} for j in self._jobs.values()]}
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("system.json", json.dumps(facts, indent=2, default=str))
            logs = log.folder(self.boot)
            for f in sorted(os.listdir(logs)) if os.path.isdir(logs) else []:
                if f.startswith("nil.log"):
                    z.write(os.path.join(logs, f), f)
        paths.give_to_user(out)
        self._reveal(out)
        return {"path": out}

    # ------------------------------------------------------------------ installing Nil on this computer
    @safe
    def install_status(self):
        return installer.status(self.demo)

    @safe
    def install_app(self):
        if self.demo:
            return {"error": "The demo can't be installed."}
        return installer.install()

    @safe
    def open_certificates(self):
        folder = certificate.folder()
        os.makedirs(folder, exist_ok=True)
        paths.give_to_user(folder)
        self._open_path(folder)
        return {"path": folder}

    def methods(self):
        return METHODS
