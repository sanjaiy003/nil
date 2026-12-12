import os
os.environ["NIL_DEMO_DELAY"] = "0"

import hashlib
import time

import pytest

from nil import bootmaker, diskmgmt
from nil.api import Api
from nil.wipe import Job


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    monkeypatch.setattr(diskmgmt.time, "sleep", lambda s: None)
    a = Api(demo=True)
    a.drives()
    return a


def drive(api, name):
    return next(d for d in api.drives()["drives"] if d["name"] == name)


def parts(layout):
    return [s for s in layout["segments"] if s["kind"] == "part"]


def test_shrink_create_delete_extend(api):
    d = drive(api, "SanDisk Cruzer Blade")
    p = parts(api.disk_layout(d["id"]))[0]
    assert "error" in api.disk_action(d["id"], "shrink", {"number": p["number"], "size": p["min_size"] - 1})
    assert api.disk_action(d["id"], "shrink", {"number": p["number"], "size": p["min_size"] + 2**30})["ok"]
    free = next(s for s in api.disk_layout(d["id"])["segments"] if s["kind"] == "free")
    r = api.disk_action(d["id"], "create", {"offset": free["offset"], "fs": "NTFS", "label": "Photos"})
    assert r["ok"] and len(parts(r["layout"])) == 2
    assert any(v["label"] == "Photos" for v in drive(api, "SanDisk Cruzer Blade")["volumes"])
    new = parts(r["layout"])[1]
    assert "Type" in api.disk_action(d["id"], "delete", {"number": new["number"]}, "nope")["error"]
    assert api.disk_action(d["id"], "delete", {"number": new["number"]}, new["confirm"])["ok"]
    first = parts(api.disk_layout(d["id"]))[0]
    assert first["can"]["extend"] is True
    assert api.disk_action(d["id"], "extend", {"number": first["number"], "size": first["max_size"]})["ok"]


def test_windows_partitions_are_locked(api):
    d = next(x for x in api.drives()["drives"] if x["protected"])
    for p in parts(api.disk_layout(d["id"])):
        assert p["can"]["delete"] == "Windows needs this partition"
        assert p["can"]["format"] == "Windows needs this partition"
        assert p["can"]["letter"] == "Windows needs this partition"
        assert "error" in api.disk_action(d["id"], "delete", {"number": p["number"]}, p["confirm"])


def test_allocate_an_erased_drive(api):
    d = drive(api, "SanDisk Cruzer Blade")
    j = api.start_wipe(d["id"], "overwrite", d["confirm"], None, None, "")["job"]   # erase, no auto-format
    while api.job(j)["state"] == "running":
        time.sleep(0.02)
    time.sleep(0.3)
    L = api.disk_layout(d["id"])
    assert L["style"] == "RAW" and L["segments"][0]["kind"] == "free"
    r = api.disk_action(d["id"], "create", {"offset": 0, "fs": "exFAT", "label": "usb"})
    assert r["ok"] and parts(r["layout"])[0]["fs"] == "exFAT"


def test_fat32_size_limit_and_bad_input():
    layout = {"style": "MBR", "size": 64 * 10**9,
              "segments": [{"kind": "free", "offset": 2**20, "size": 63 * 10**9, "can": {"create": True}}]}
    diskmgmt.SYSTEM = "Windows"
    with pytest.raises(diskmgmt.DiskError):
        diskmgmt.validate(layout, "create", {"offset": 2**20, "fs": "FAT32"}, "")
    with pytest.raises(diskmgmt.DiskError):
        diskmgmt.validate(layout, "create", {"offset": 2**20, "size": 2**20, "fs": "exFAT"}, "")


def test_parted_output_parses():
    text = ("BYT;\n/dev/sdb:32015679488B:scsi:512:512:msdos:SanDisk Cruzer:;\n"
            "1:1048576B:16000000000B:15998951424B:ntfs::;\n"
            "2:16000000000B:32000000000B:16000000000B:fat32::lba;\n")
    style, size, ps = diskmgmt.parse_parted(text)
    assert style == "MBR" and size == 32015679488 and [p["fs"] for p in ps] == ["NTFS", "FAT32"]


def _fake_iso(path, name=b"NILBOOT"):
    with open(path, "wb") as f:
        f.write(bytes(32768) + b"\x01CD001\x01\x00" + b" " * 32 + name.ljust(32) + bytes(4096))


def test_boot_image_arrives_in_parts_and_is_joined_and_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(bootmaker, "data_dir", lambda: str(tmp_path))
    whole = tmp_path / "src.iso"
    _fake_iso(whole)
    data = whole.read_bytes()
    (tmp_path / "nil-boot.iso.part1").write_bytes(data[:20000])
    (tmp_path / "nil-boot.iso.part2").write_bytes(data[20000:])
    (tmp_path / "nil-boot.iso.sha256").write_text(hashlib.sha256(data).hexdigest() + "  nil-boot.iso\n")
    assert not bootmaker.image_info(False)["available"] and bootmaker.image_info(False)["parts"] == 2
    job = Job(device={"id": "boot-image", "demo": False}, method="boot_image")
    bootmaker.run_assemble(job)
    assert job.state == "done", job.error
    info = bootmaker.image_info(False)
    assert info["available"] and info["checked"] and not bootmaker.parts()


def test_damaged_or_wrong_image_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(bootmaker, "data_dir", lambda: str(tmp_path / "data"))
    other = tmp_path / "ubuntu.iso"
    _fake_iso(other, b"UBUNTU")
    job = Job(device={"id": "boot-image", "demo": False}, method="boot_image")
    bootmaker.run_import(job, str(other))
    assert job.state == "failed" and "isn't a Nil Boot image" in job.error
    good = tmp_path / "nil-boot.iso"
    _fake_iso(good)
    os.makedirs(tmp_path / "data", exist_ok=True)
    (tmp_path / "data" / "nil-boot.iso.sha256").write_text("0" * 64)
    job = Job(device={"id": "boot-image", "demo": False}, method="boot_image")
    bootmaker.run_import(job, str(good))
    assert job.state == "failed" and "damaged" in job.error


def test_boot_stick_gets_partition_tables_last_and_matches(tmp_path, monkeypatch):
    from nil import wipe
    img = tmp_path / "nil-boot.iso"
    data = os.urandom(5 * 1024 * 1024 + 2048)
    img.write_bytes(data)
    stick = tmp_path / "stick.img"
    stick.write_bytes(b"\xAA" * (8 * 1024 * 1024))
    monkeypatch.setattr(wipe, "_prepare", lambda job: None)
    monkeypatch.setattr(bootmaker, "data_dir", lambda: str(tmp_path))
    (tmp_path / "nil-boot.iso.sha256").write_text(hashlib.sha256(data).hexdigest() + "  nil-boot.iso\n")
    monkeypatch.setattr(wipe, "_finish_platform", lambda job: None)
    order = []
    real = bootmaker._write_range
    monkeypatch.setattr(bootmaker, "_write_range", lambda job, fd, src, a, b, t0: (order.append(a), real(job, fd, src, a, b, t0)))
    job = Job(device={"id": "s", "demo": False, "path": str(stick), "size": 8 * 1024 * 1024}, method="make_boot")
    bootmaker.run_make(job, str(img))
    assert job.state == "done", job.error
    assert order == [bootmaker.HEAD, 0]
    assert stick.read_bytes()[:len(data)] == data


def test_boot_stick_refuses_a_changed_image(tmp_path, monkeypatch):
    from nil import wipe
    img = tmp_path / "nil-boot.iso"
    img.write_bytes(b"x" * 4096)
    (tmp_path / "nil-boot.iso.sha256").write_text("0" * 64 + "  nil-boot.iso\n")
    monkeypatch.setattr(bootmaker, "data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(wipe, "_prepare", lambda job: None)
    monkeypatch.setattr(wipe, "_finish_platform", lambda job: None)
    stick = tmp_path / "stick.img"
    stick.write_bytes(bytes(8192))
    job = Job(device={"id": "s", "demo": False, "path": str(stick), "size": 8192}, method="make_boot")
    bootmaker.run_make(job, str(img))
    assert job.state == "failed" and "changed or damaged" in job.error and stick.read_bytes() == bytes(8192)


def test_partition_input_cant_reach_powershell():
    with pytest.raises(diskmgmt.DiskError):
        diskmgmt.validate({"style": "RAW", "segments": [], "can_initialize": True}, "initialize", {"style": "GPT; calc"}, "")
    ran = []
    old = diskmgmt._ps
    diskmgmt._ps = lambda cmd, *a, **k: ran.append(cmd)
    try:
        with pytest.raises(diskmgmt.DiskError):
            diskmgmt._windows_action({"number": 1, "size": 10**10}, "initialize", {"style": "GPT; calc"})
        with pytest.raises(diskmgmt.DiskError):
            diskmgmt._windows_action({"number": 1, "size": 10**10}, "format", {"number": 1, "fs": "NTFS; calc"})
        with pytest.raises(diskmgmt.DiskError):
            diskmgmt._windows_action({"number": 1, "size": 10**10}, "letter", {"number": 1, "letter": "C"})
    finally:
        diskmgmt._ps = old
    assert ran == []


def test_full_size_partition_goes_where_chosen():
    layout = {"style": "GPT", "size": 64 * 10**9, "segments": [
        {"kind": "free", "offset": MB_, "size": 2 * 10**9, "can": {"create": True}},
        {"kind": "part", "number": 1, "offset": 2 * 10**9 + MB_, "size": 10 * 10**9, "can": {}},
        {"kind": "free", "offset": 12 * 10**9 + MB_, "size": 50 * 10**9, "can": {"create": True}}]}
    args = {"offset": MB_, "size": None, "fs": "exFAT"}
    diskmgmt.validate(layout, "create", args, "")
    assert args["offset"] == MB_ and 0 < args["size"] <= 2 * 10**9
    ran = []
    old = diskmgmt._ps
    diskmgmt._ps = lambda cmd, *a, **k: ran.append(cmd)
    try:
        diskmgmt._windows_action({"number": 1, "size": 64 * 10**9}, "create", args)
    finally:
        diskmgmt._ps = old
    assert f"-Offset {MB_} -Size {args['size']}" in ran[0] and "UseMaximumSize" not in ran[0]


MB_ = 1024 * 1024


def test_imported_certificates_must_be_genuine_and_get_countersigned(tmp_path, monkeypatch):
    from nil import certificate, sign
    stick, dest = tmp_path / "stick", tmp_path / "docs"
    stick.mkdir()
    job = {"id": "abc123def", "device": {"name": "Laptop SSD", "serial": "S1", "size": 10**9}, "grade": "VERIFIED",
           "finished": 1, "started": 0, "method_title": "NVMe sanitize"}
    good = certificate.render(job)
    (stick / "good.html").write_text(good, encoding="utf-8")
    (stick / "forged.html").write_text(good.replace("Laptop SSD", "Other SSD"), encoding="utf-8")
    (stick / "junk.html").write_text("<html>hello</html>", encoding="utf-8")
    monkeypatch.setattr(bootmaker, "find_cert_folders", lambda demo: [str(stick)])
    r = bootmaker.import_certificates(str(dest), False)
    assert r == {"imported": 1, "rejected": 2}
    b = certificate.extract(next(dest.iterdir()).read_text(encoding="utf-8"))
    assert sign.verify(b) and b["record"]["nil_boot_signature"]["signature"] and b["key_fingerprint"] == sign.my_fingerprint()


def test_server_wont_serve_files_outside_the_interface(tmp_path):
    import threading
    import urllib.request
    import main
    srv = main.make_server(Api(demo=True), 0, None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    for bad in ("/../main.py", "/..%2fmain.py", "/../ui2/x"):
        try:
            code = urllib.request.urlopen(f"http://127.0.0.1:{port}{bad}").status
        except urllib.error.HTTPError as e:
            code = e.code
        assert code == 404, bad
    srv.shutdown()
