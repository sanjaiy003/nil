"""Linux / Nil Boot logic, the dev server, the adb loop and the boot pen drive maker."""
import os
os.environ["NIL_DEMO_DELAY"] = "0"

import json
import threading
import time
import urllib.request

import pytest

from nil import bootmaker, devices, linux_disk, phone
from nil.wipe import BEST_EFFORT, VERIFIED, chain_for, plan_for


def test_linux_plans_use_firmware_erase_on_nil_boot():
    ssd = {"kind": "ssd", "bus": "SATA"}
    p = plan_for(ssd, "linux", {"secure_erase": True, "enhanced": True})
    assert p["grade"] == VERIFIED and [m["id"] for m in p["methods"]][:2] == ["ata_erase_enhanced", "ata_erase"]
    assert plan_for(ssd, "windows")["grade"] == BEST_EFFORT
    assert "Nil boot pen drive" in plan_for(ssd, "windows")["why"]
    nvme = {"kind": "nvme", "bus": "NVME"}
    p = plan_for(nvme, "linux", {"sanitize_crypto": False, "sanitize_block": False, "format_crypto": True})
    assert [m["id"] for m in p["methods"]] == ["nvme_format_crypto", "overwrite"] and p["grade"] == VERIFIED
    assert plan_for(nvme, "linux", {"format_crypto": False})["grade"] == BEST_EFFORT
    p = plan_for(nvme, "linux", {"format": True})
    assert [m["id"] for m in p["methods"]] == ["nvme_format_erase", "overwrite"] and p["grade"] == VERIFIED


def test_firmware_commands_never_go_through_usb_adapters():
    p = plan_for({"kind": "ssd", "bus": "USB"}, "linux", {"secure_erase": True})
    assert all(m["id"].startswith("overwrite") for m in p["methods"]) and "USB adapters" in p["why"]
    p = plan_for({"kind": "nvme", "bus": "USB"}, "windows")
    assert all(m["id"].startswith("overwrite") for m in p["methods"])


def test_fallback_chain():
    assert chain_for("ata_erase_enhanced", ["ata_erase_enhanced", "ata_erase", "overwrite"]) == \
        ["ata_erase_enhanced", "ata_erase", "overwrite"]
    assert chain_for("overwrite", ["overwrite"]) == ["overwrite"]


def test_linux_detection_protects_the_boot_stick():
    raw = {"blockdevices": [
        {"name": "nvme0n1", "model": "Samsung SSD 980 1TB", "serial": "S1", "size": 10**12, "rota": False, "tran": "nvme",
         "type": "disk", "rm": False, "children": [{"name": "nvme0n1p3", "label": "Windows", "fstype": "ntfs",
                                                   "size": 9 * 10**11, "fsused": 4 * 10**11, "mountpoints": [None]}]},
        {"name": "sda", "model": "Cruzer Blade", "vendor": "SanDisk", "serial": "S2", "size": 16 * 10**9, "rota": False,
         "tran": "usb", "type": "disk", "rm": True, "children": [{"name": "sda1", "fstype": "iso9660", "size": 10**9,
                                                                  "mountpoints": ["/cdrom"]}]},
        {"name": "loop0", "type": "loop", "size": 1}]}
    out = {d["path"]: d for d in devices.linux_from_raw(raw, {"sda"}, live=True)}
    assert set(out) == {"/dev/nvme0n1", "/dev/sda"}
    assert out["/dev/sda"]["protected"] == "This is the Nil boot pen drive"
    assert out["/dev/nvme0n1"]["protected"] == "" and out["/dev/nvme0n1"]["kind"] == "nvme"
    assert out["/dev/nvme0n1"]["volumes"][0]["label"] == "Windows"


def test_windows_protects_pagefile_and_shows_volumes():
    raw = json.loads(json.dumps(devices._DEMO_RAW))
    raw["page"] = [{"Name": "E:\\pagefile.sys"}]
    out = {d["number"]: d for d in devices.windows_from_raw(raw)}
    assert "page file" in out[1]["protected"]
    assert out[3]["volumes"][0]["letter"] == "G" and out[3]["volumes"][0]["label"] == "RAVI"


def test_hdparm_and_nvme_parsers():
    t = "Security: \n\t\tsupported\n\tnot\tenabled\n\tnot\tlocked\n\tnot\tfrozen\n\t\tsupported: enhanced erase\n" \
        "\t2min for SECURITY ERASE UNIT. 2min for ENHANCED SECURITY ERASE UNIT.\n"
    i = linux_disk.parse_hdparm_identify(t)
    assert i["secure_erase"] and i["enhanced"] and not i["frozen"] and not i["enabled"]
    assert linux_disk.parse_hpa("max sectors = 100/200, HPA is enabled") == (100, 200)
    assert linux_disk.parse_nvme_caps({"sanicap": 1, "oacs": 2, "fna": 4})["format_crypto"]


def test_adb_fill_stops_by_free_space_even_when_adb_always_says_success(monkeypatch):
    free = {"v": 2048 * 1024}                        # KB
    def fake_adb(serial, *args, timeout=30):
        cmd = " ".join(args)
        if cmd.startswith("shell df"):
            return f"Filesystem 1K-blocks Used Available Use% Mounted\n/data/media 9999999 1 {free['v']} 1% /sdcard\n"
        if "dd if=/dev/zero" in cmd:
            free["v"] = max(0, free["v"] - 256 * 1024)
        return ""                                     # always "success", like adb on Android 6 and older
    monkeypatch.setattr(phone, "_adb", fake_adb)
    from nil.wipe import Job
    job = Job(device={"id": "p", "serial": "x", "demo": False, "free_bytes": 2 << 30}, method="fill")
    t = threading.Thread(target=phone.run_fill, args=(job,))
    t.start(); t.join(10)
    assert not t.is_alive() and job.state == "done"


def test_locking_accounts_include_xiaomi_and_samsung():
    locks = phone.locking_accounts([{"name": "a", "type": "com.xiaomi"}, {"name": "b", "type": "com.osp.app.signin"},
                                    {"name": "c", "type": "com.whatsapp"}])
    assert [l["brand"] for l in locks] == ["Mi account", "Samsung account"]


def test_boot_drive_maker_demo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from nil.api import Api
    api = Api(demo=True)
    drives = api.drives()["drives"]
    stick = next(d for d in drives if d["boot_ok"])
    assert stick["kind"] in ("usb", "sd")
    assert not next(d for d in drives if d["kind"] == "hdd")["boot_ok"]   # internal drives can't become boot sticks
    j = api.make_boot_drive(stick["id"], stick["confirm"])["job"]
    while api.job(j)["state"] == "running":
        time.sleep(0.02)
    s = api.job(j)
    assert s["state"] == "done" and s["grade"] == "READY" and "matches" in s["verify_summary"]


def test_dev_server_refuses_cross_site_requests():
    from main import make_server
    from nil.api import Api
    srv = make_server(Api(demo=True), 0, "secret-token")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(headers):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/info", data=b"[]", headers=headers, method="POST")
        try:
            return urllib.request.urlopen(req).status
        except urllib.error.HTTPError as e:
            return e.code
    assert post({"Content-Type": "text/plain"}) == 403                    # simple cross-site form post
    assert post({"Content-Type": "application/json"}) == 403              # no token
    assert post({"Content-Type": "application/json", "X-Nil-Token": "secret-token"}) == 200
    srv.shutdown()


def test_serve_mode_refuses_real_drives(monkeypatch):
    import sys
    import main
    monkeypatch.setattr(sys, "argv", ["main.py", "--serve"])
    with pytest.raises(SystemExit):
        main.main()


def test_offline_disks_are_restored(tmp_path, monkeypatch):
    from nil import winprep
    monkeypatch.setattr(winprep, "SYSTEM", "Windows")
    monkeypatch.setattr(winprep, "OFFLINE_FILE", str(tmp_path / "off.json"))
    monkeypatch.setattr(winprep, "STATE_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(winprep, "ps", lambda cmd, timeout=120: calls.append(cmd))
    winprep._remember_offline(3, "ABC", True)
    assert winprep.restore_offline_disks() == [3]
    assert any("Number 3 -IsOffline $false" in c for c in calls)
    assert not os.path.exists(tmp_path / "off.json")


def test_nil_stick_found_by_label_even_when_not_mounted():
    raw = {"blockdevices": [{"name": "sdb", "label": "NILBOOT", "type": "disk", "children": [{"name": "sdb2", "label": "NILEFI"}]},
                            {"name": "sda", "type": "disk", "children": [{"name": "sda1", "label": "Windows"}]}]}
    assert devices.nil_stick_names(raw) == {"sdb"}


def test_linux_names_drop_generic_vendor():
    raw = {"blockdevices": [{"name": "sda", "vendor": "ATA     ", "model": "WDC_WD10EZEX-08WN4A0", "size": 10**12,
                             "rota": True, "tran": "sata", "type": "disk", "serial": "X"}]}
    d = devices.linux_from_raw(raw)[0]
    assert d["name"] == "WD Blue 1 TB" and d["kind"] == "hdd"


def test_decoded_name_trusts_real_capacity():
    from nil import detect
    assert detect.name_with_real_capacity("WD Blue 1 TB", 1_000_204_886_016) == "WD Blue 1 TB"
    assert detect.name_with_real_capacity("WD Blue 1 TB", 2_000_398_934_016) == "WD Blue 2 TB"


def test_device_watch_fingerprint_changes_when_a_disk_appears(monkeypatch):
    from nil import watch
    assert watch.signature(True) == "demo"
    disks = ["nvme0n1", "loop0"]
    monkeypatch.setattr(watch.os, "listdir", lambda p: list(disks))
    monkeypatch.setattr(watch, "SYSTEM", "Linux")
    a = watch.signature(False, phones=False)
    disks.append("sdb")
    b = watch.signature(False, phones=False)
    assert a != b and "loop0" not in a


def test_engine_side_watcher_tells_the_window(tmp_path, monkeypatch):
    import main
    from nil.api import Api
    sig = tmp_path / "sig"
    sig.write_text("one")
    monkeypatch.setenv("NIL_TEST_SIG_FILE", str(sig))
    calls = []

    class Window:
        def evaluate_js(self, code):
            calls.append(code)
    api = Api(demo=True)
    main.start_device_watcher(api, Window())
    time.sleep(2)
    sig.write_text("two")                      # a drive was plugged in
    time.sleep(2.5)
    assert any("nilDevicesChanged" in c for c in calls)


def test_demo_drives_ignore_where_nil_is_installed(monkeypatch):
    """On a PC where Nil sits on D:, the made-up demo drives must not inherit that guard (real drives do)."""
    from nil import devices
    monkeypatch.setattr(devices.os.path, "abspath", lambda p: "D:\\nil\\Nil.exe")
    assert devices._protected_letters({}, guard_self=True) == {"D": "Nil itself is running from it"}
    assert devices._protected_letters({}, guard_self=False) == {}
    nvme = [d for d in devices.demo_devices() if d["kind"] == "nvme"]
    assert nvme and any(d["protected"] == "" for d in nvme)
