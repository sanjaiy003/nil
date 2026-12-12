import os
import time

import pytest

from nil import certificate, files, inspect_drive
from nil.wipe import Job


def test_free_space_fills_and_cleans_up(tmp_path):
    job = Job(device={"id": "v", "demo": True, "kind": "hdd"}, method="free_space")
    files.run_free_space(job, str(tmp_path), reserve=max(0, __import__("shutil").disk_usage(tmp_path).free - 40 * 1024 * 1024))
    assert job.state == "done", job.error
    assert job.done >= 39 * 1024 * 1024 and list(tmp_path.iterdir()) == []


def test_shred_overwrites_and_removes(tmp_path):
    keep = tmp_path / "keep.txt"
    keep.write_text("stay")
    d = tmp_path / "secret"
    (d / "sub").mkdir(parents=True)
    (d / "a.jpg").write_bytes(b"\xff\xd8\xff\xe0" + os.urandom(5000))
    (d / "sub" / "b.pdf").write_bytes(b"%PDF-1.7" + os.urandom(3000))
    job = Job(device={"id": "s", "demo": False}, method="shred")
    files.run_shred(job, [str(d)])
    assert job.state == "done" and job.grade == "BEST_EFFORT", job.error
    assert not d.exists() and keep.read_text() == "stay"


SYSTEM_PLACES = ([os.environ.get("SystemRoot", r"C:\Windows"), "C:\\", os.path.expanduser("~")] if os.name == "nt"
                 else ["/usr/bin", "/", os.path.expanduser("~")])


@pytest.mark.parametrize("p", SYSTEM_PLACES)
def test_shred_refuses_system_and_whole_drives(p):
    assert files.plan_shred([p])["refused"]


def test_check_finds_traces_of_files(tmp_path):
    img = tmp_path / "used.img"
    data = bytearray(32 << 20)
    for off, magic in ((1 << 20, b"\xff\xd8\xff\xe1"), (5 << 20, b"%PDF-1.4"), (9 << 20, b"SQLite format 3\x00"),
                       (12 << 20, b"\x00\x00\x00\x18ftypmp42"), ((13 << 20) + 7, b"%PDF-1.4")):   # last one isn't on a sector start
        data[off:off + len(magic)] = magic
    img.write_bytes(bytes(data))
    job = Job(device={"id": "d", "demo": False, "path": str(img), "size": len(data), "kind": "hdd"}, method="check")
    inspect_drive.run_check(job, "full")
    assert job.state == "done" and job.grade == "FAILED"
    assert job.result["found"] == {"photos": 1, "documents": 1, "databases": 1, "videos": 1}


def test_check_says_blank_drive_is_empty(tmp_path):
    img = tmp_path / "blank.img"
    img.write_bytes(bytes(8 << 20))
    job = Job(device={"id": "d", "demo": False, "path": str(img), "size": 8 << 20, "kind": "usb"}, method="check")
    inspect_drive.run_check(job, "quick")
    assert job.grade == "VERIFIED" and "Looks empty" in job.result["verdict"]


def test_history_and_csv_never_run_formulas(tmp_path, monkeypatch):
    monkeypatch.setattr(certificate, "folder", lambda: str(tmp_path))
    job = {"id": "x1y2z3", "device": {"name": "=HYPERLINK(\"evil\")", "serial": "S9"}, "grade": "VERIFIED", "finished": time.time(), "started": 0}
    certificate.save(job, {"customer": "@SUM(A1)"})
    rows = certificate.history()
    assert len(rows) == 1 and rows[0]["valid"] and rows[0]["mine"]
    csv = certificate.history_csv(rows)
    assert "'=HYPERLINK" in csv and "'@SUM" in csv


def test_profile_rejects_bad_logo():
    with pytest.raises(ValueError):
        certificate.save_profile({"name": "Shop", "logo": "javascript:alert(1)"})
