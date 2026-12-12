import os
os.environ["NIL_DEMO_DELAY"] = "0"

import time

import pytest

from nil import devices
from nil.api import Api
from nil.wipe import BEST_EFFORT, VERIFIED, Job, run_job


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    a = Api(demo=True)
    a.drives()
    return a


def wait(api, job_id, limit=60):
    t = time.time()
    while time.time() - t < limit:
        s = api.job(job_id)
        if s["state"] != "running":
            return s
        time.sleep(0.02)
    raise TimeoutError


def all_zero(path):
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            if chunk.count(0) != len(chunk):
                return False
    return True


def by(api, **match):
    return next(d for d in api.drives()["drives"] if all(d.get(k) == v for k, v in match.items()))


def test_hdd_overwrite_is_verified_and_really_zero(api):
    d = by(api, kind="hdd")
    assert not all_zero(d["path"])
    s = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    assert s["state"] == "done" and s["grade"] == VERIFIED and s["standard"] == "NIST SP 800-88 Rev. 2 Clear"
    assert all_zero(d["path"]) and "all blank" in s["verify_summary"]


def test_flash_overwrite_is_capped_at_best_effort(api):
    d = by(api, kind="usb")
    s = wait(api, api.start_wipe(d["id"], "overwrite_random", d["confirm"])["job"])
    assert s["grade"] == BEST_EFFORT and all_zero(d["path"])
    assert any("spare" in n for n in s["notes"])


def test_nvme_sanitize_changes_every_sample_and_cannot_be_cancelled(api):
    d = by(api, kind="nvme", protected="")
    j = api.start_wipe(d["id"], "sanitize_crypto", d["confirm"])["job"]
    seen_uncancellable = False
    while api.job(j)["state"] == "running":
        s = api.job(j)
        if s["phase"] == "sanitize":
            seen_uncancellable = not s["cancellable"]
            assert "can't be interrupted" in api.cancel(j)["error"]
        time.sleep(0.01)
    s = api.job(j)
    assert s["grade"] == VERIFIED and "0 unchanged" in s["verify_summary"] and s["standard"] == "NIST SP 800-88 Rev. 2 Purge"
    assert seen_uncancellable


def test_nvme_firmware_refusal_falls_back_honestly(api, monkeypatch):
    import nil.wipe as w
    monkeypatch.setattr(w, "_firmware", lambda job, m: (_ for _ in ()).throw(RuntimeError("refused")))
    d = by(api, kind="nvme", protected="")
    s = wait(api, api.start_wipe(d["id"], "sanitize_crypto", d["confirm"])["job"])
    assert s["grade"] == BEST_EFFORT and s["method_used"] == "overwrite"
    assert not any("Sanitize erases all" in n for n in s["notes"])
    assert any("refused its firmware erase" in n for n in s["notes"])


def test_system_and_pagefile_drives_are_refused(api):
    d = by(api, number=6)
    assert d["protected"] == "Windows is running from it"
    assert "never wipe" in api.start_wipe(d["id"], "overwrite", d["confirm"])["error"]


def test_wrong_confirmation_is_refused(api):
    d = by(api, kind="hdd")
    assert "Type" in api.start_wipe(d["id"], "overwrite", "nope")["error"]


def test_wrong_method_for_device_is_refused(api):
    d = by(api, kind="usb")
    assert "doesn't apply" in api.start_wipe(d["id"], "sanitize_crypto", d["confirm"])["error"]


def test_replugged_drive_is_never_confused(api, monkeypatch):
    d = by(api, kind="usb")
    swapped = dict(d, path=r"\\.\PhysicalDrive9")
    monkeypatch.setattr(devices, "find", lambda i, demo: swapped)
    assert "changed" in api.start_wipe(d["id"], "overwrite", d["confirm"])["error"]
    monkeypatch.setattr(devices, "find", lambda i, demo: None)
    assert "unplugged" in api.start_wipe(d["id"], "overwrite", d["confirm"])["error"]


def test_ids_are_stable_across_disk_numbers():
    a = devices.stable_id("4C530001230811", "Cruzer Blade", 32 * 10**9, "win3")
    b = devices.stable_id("4C530001230811", "Cruzer Blade", 32 * 10**9, "win7")
    assert a == b


def test_cancel_marks_device_not_clean(api):
    d = by(api, kind="hdd")
    j = api.start_wipe(d["id"], "overwrite_random", d["confirm"])["job"]
    while api.job(j)["phase"] in ("health", "prepare"):
        time.sleep(0.005)
    api.cancel(j)
    s = wait(api, j)
    assert s["state"] == "cancelled" and s["grade"] == "FAILED"


def test_failed_verification_is_detected(tmp_path, monkeypatch):
    path = tmp_path / "disk.img"
    path.write_bytes(b"x" * (8 << 20))
    dev = {"id": "t", "name": "t", "model": "t", "serial": "", "size": 8 << 20, "kind": "hdd", "bus": "SATA",
           "path": str(path), "demo": True, "is_system": False, "protected": ""}
    import nil.wipe as w
    real = w.write_pass
    monkeypatch.setattr(w, "write_pass", lambda job, size, p, **k: real(job, size - (1 << 20), p, **k))
    job = Job(device=dev, method="overwrite")
    run_job(job)
    assert job.grade == "FAILED" and "Do not" in job.error


def test_moved_sectors_cap_a_hard_drive(api, monkeypatch):
    from nil import health
    bad = health.parse({"smart_status": {"passed": True},
                        "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 12}}]}})
    monkeypatch.setattr(health, "demo", lambda d: bad)
    d = by(api, kind="hdd")
    api.health(d["id"])
    d = by(api, kind="hdd")
    assert d["plan"]["grade"] == BEST_EFFORT and "12 sectors" in d["plan"]["why"]
    s = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    assert s["grade"] == BEST_EFFORT


def test_format_after_wipe(api):
    d = by(api, kind="sd")
    j = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    r = api.format_drive(j["id"], "exFAT", "camera")
    assert r["ok"] and "exFAT" in r["message"] and "CAMERA" in r["message"]
    assert api.job(j["id"])["formatted"]


def test_phone_flows_and_certificate(api):
    ph = {p["id"]: p for p in api.phones()["phones"]}
    assert ph["demo-pixel"]["plan"]["grade"] == "CONFIRMED"          # Nil can't check an Android reset itself
    assert any(s["id"] == "accounts" for s in ph["demo-pixel"]["plan"]["steps"])
    old = ph["demo-oldandroid"]["plan"]
    assert old["grade"] == BEST_EFFORT and any(s["id"] == "fill" for s in old["steps"])
    fill = wait(api, api.start_fill("demo-oldandroid")["job"])
    assert fill["state"] == "done"
    rec = api.job(api.finish_phone("demo-oldandroid", fill["id"])["job"])
    assert rec["grade"] == BEST_EFFORT
    # bug 3: phone certificates used to crash
    cert = api.certificate(rec["id"])
    assert "path" in cert and os.path.exists(cert["path"])
    # iPhone gets Verified only when Nil checked it
    assert api.job(api.finish_phone("demo-iphone", None, False)["job"])["grade"] == "CONFIRMED"
    assert api.job(api.finish_phone("demo-iphone", None, True)["job"])["grade"] == VERIFIED


def test_unencrypted_phone_without_fill_is_not_clean(api):
    api.phones()
    assert api.job(api.finish_phone("demo-oldandroid", None)["job"])["grade"] == "FAILED"


def test_certificate_is_signed_and_tamper_evident(api):
    from nil import certificate, sign
    d = by(api, kind="sd")
    j = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    path = api.certificate(j["id"])["path"]
    text = open(path, encoding="utf-8").read()
    assert "Best-effort erase" in text and "DEMO" in text and "Signer code" in text
    bundle = certificate.extract(text)
    assert sign.verify(bundle)
    bundle["record"]["result"] = "VERIFIED"
    assert not sign.verify(bundle)


def test_errors_never_escape_the_bridge(api):
    assert "error" in api.health("does-not-exist")
    assert "error" in api.reboot_recovery("nope")


def test_parallel_overwrite_really_zeroes_everything(tmp_path, monkeypatch):
    import nil.wipe as w
    path = tmp_path / "big.img"
    size = 5 * w.BLOCK + 12288                       # not a whole number of blocks
    path.write_bytes(b"\xab" * size)
    dev = {"id": "p", "name": "p", "model": "p", "serial": "", "size": size, "kind": "usb", "bus": "USB",
           "path": str(path), "demo": False, "protected": ""}
    job = Job(device=dev, method="overwrite", verify="full")
    monkeypatch.setattr(w, "_prepare", lambda job: None)
    monkeypatch.setattr(w, "_finish_platform", lambda job: None)
    job.health = {"available": False, "warnings": []}
    run_job(job)
    assert job.state == "done" and all_zero(path) and "Full read-back" in job.verify_summary


def test_quick_check_covers_start_end_and_spread():
    from nil.wipe import quick_offsets, QUICK_EDGE
    size = 62 * 10**9
    regions = quick_offsets(size)
    assert regions[0] == (0, QUICK_EDGE)
    assert regions[1][0] + regions[1][1] == size
    starts = sorted(o for o, _ in regions[2:])
    assert len(starts) > 1000 and starts[0] < size * 0.01 and starts[-1] > size * 0.99
    assert sum(n for _, n in regions) < 0.03 * size    # a few % of the drive, not all of it


def test_quick_check_catches_leftover_data(tmp_path):
    import nil.wipe as w
    path = tmp_path / "d.img"
    path.write_bytes(bytes(256 << 20))
    with open(path, "r+b") as f:
        f.write(b"PARTITION TABLE")                  # left at the very start
    dev = {"id": "q", "path": str(path), "demo": False, "size": 256 << 20}
    job = Job(device=dev, method="overwrite")
    assert not w._verify_zero(job, 256 << 20, "quick")


def test_quick_check_on_a_hard_drive_is_not_called_verified(api):
    d = by(api, kind="hdd")
    s = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"], "quick")["job"])
    assert s["grade"] == BEST_EFFORT and s["verify"] == "quick" and "Quick check" in s["verify_summary"]


def test_pen_drives_default_to_quick_check_and_total_time_is_estimated():
    from nil.wipe import plan_for
    assert plan_for({"kind": "usb", "bus": "USB"}, "windows")["verify_default"] == "quick"
    assert plan_for({"kind": "hdd", "bus": "SATA"}, "windows")["verify_default"] == "full"
    j = Job(device={"id": "x", "demo": False}, method="overwrite")
    j.phase, j.total, j.done, j.speed = "write_zero", 62 * 10**9, 0, 14 * 10**6
    j.remaining = [("write", 62 * 10**9), ("verify", 62 * 10**9)]
    full = j.eta_total()
    j.remaining = [("write", 62 * 10**9), ("verify", 0)]
    assert j.eta_total() < full and abs(j.eta_total() - (62e9 / 14e6 + 30)) < 1


def _smart_job(tmp_path, monkeypatch, layout):
    import nil.wipe as w
    path = tmp_path / "s.img"
    data = b"".join({"d": b"SECRET" * 174763, "f": b"\xff" * (1 << 20), "z": bytes(1 << 20)}[c][: 1 << 20] for c in layout)
    path.write_bytes(data)
    dev = {"id": "s", "name": "s", "model": "s", "serial": "", "size": len(data), "kind": "usb", "bus": "USB",
           "path": str(path), "demo": False, "protected": ""}
    monkeypatch.setattr(w, "_prepare", lambda job: None)
    monkeypatch.setattr(w, "_finish_platform", lambda job: None)
    job = Job(device=dev, method="overwrite", smart=True, verify="quick")
    job.health = {"available": False, "warnings": []}
    run_job(job)
    return job, path.read_bytes()


def test_smart_erase_only_writes_where_data_is(tmp_path, monkeypatch):
    layout = ("d" + "z" * 40) * 3 + "f" * 8              # 131 MB: three islands of data far apart, then blank FF
    job, out = _smart_job(tmp_path, monkeypatch, layout)
    assert job.state == "done" and job.grade == "BEST_EFFORT"
    assert b"SECRET" not in out
    assert job.smart_stats["written"] == 3 << 20 and not job.smart_stats["blind"]
    assert out[-(1 << 20):] == b"\xff" * (1 << 20)          # blank 0xFF space was left alone
    assert "every sector checked" in job.verify_summary


def test_small_blank_gaps_are_bridged_into_one_long_write():
    from nil.wipe import merge_extents, GAP
    M = 1 << 20
    assert merge_extents([(0, M), (5 * M, M), (GAP * 3, M)]) == [(0, 6 * M), (GAP * 3, M)]


def test_flash_and_hard_drives_get_one_steady_stream():
    from nil.wipe import job_workers, WORKERS
    assert job_workers({"kind": "usb", "bus": "USB"}) == 1
    assert job_workers({"kind": "sd", "bus": "SD"}) == 1
    assert job_workers({"kind": "hdd", "bus": "SATA"}) == 1
    assert job_workers({"kind": "ssd", "bus": "USB"}) == 1
    assert job_workers({"kind": "nvme", "bus": "NVME"}) == WORKERS


def test_smart_erase_stops_looking_on_a_full_drive(tmp_path, monkeypatch):
    job, out = _smart_job(tmp_path, monkeypatch, "d" * 160)
    assert job.state == "done" and job.smart_stats["blind"] and b"SECRET" not in out


def test_blank_detection():
    from nil.wipe import is_blank, _dirty_runs, SUB
    assert is_blank(bytes(3 * SUB)) and is_blank(b"\xff" * SUB + bytes(SUB))
    assert not is_blank(bytes(SUB) + b"x")
    data = bytes(SUB) + b"a" * SUB + b"b" * SUB + bytes(SUB) + b"c" * SUB
    assert _dirty_runs(data) == [(SUB, 2 * SUB), (4 * SUB, SUB)]


def test_quick_check_regions_sit_on_the_blank_grid():
    from nil.wipe import quick_offsets, SUB
    assert all(o % SUB == 0 for o, _ in quick_offsets(50_331_648)[1:])
    assert all(o % SUB == 0 for o, _ in quick_offsets(62 * 10**9))


def test_smart_erase_writes_strictly_front_to_back(tmp_path, monkeypatch):
    """The pattern cheap pen drives need: one stream, every write starting where the last one ended
    or further on, never jumping back, never two at once."""
    import nil.wipe as w
    log, pos = [], {}
    real_lseek, real_write = os.lseek, os.write

    def lseek(fd, off, how):
        pos[fd] = off
        return real_lseek(fd, off, how)

    def write(fd, buf):
        log.append((pos.get(fd, 0), len(buf), __import__("threading").get_ident()))
        pos[fd] = pos.get(fd, 0) + len(buf)
        return real_write(fd, buf)

    monkeypatch.setattr(w.os, "lseek", lseek)
    monkeypatch.setattr(w.os, "write", write)
    layout = ("d" + "z" * 40) * 4 + ("dz" * 20)
    job, out = _smart_job(tmp_path, monkeypatch, layout)
    assert job.state == "done" and b"SECRET" not in out
    offsets = [o for o, _, _ in log]
    assert offsets == sorted(offsets)
    assert len({t for _, _, t in log}) == 1


def test_erase_leaves_the_drive_formatted_and_usable(api):
    d = by(api, kind="usb")
    s = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    assert s["state"] == "done" and "exFAT" in s["formatted"]
    after = by(api, id=d["id"])
    assert after["volumes"][0]["fs"] == "exFAT" and after["volumes"][0]["used"] == 0
    assert after["volumes"][0]["label"] == "USB"          # never the old owner's label
    s2 = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"], None, None, "")["job"])
    assert s2["formatted"] == ""                           # can be turned off


def test_map_shows_what_is_really_on_the_drive(api):
    d = by(api, kind="sd")
    before = api.peek(d["id"])["cells"]
    assert 0.2 < sum(before) / len(before) < 0.7           # the demo card holds data in places
    wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    after = api.peek(d["id"])["cells"]
    assert sum(after) == 0                                  # blank after the erase
    api.drives()
    assert sum(api.peek(d["id"])["cells"]) == 0             # and still blank after a refresh


def test_tests_never_open_anything_on_screen(api, monkeypatch):
    """Making a certificate opens it in the app, but never while tests or builds run."""
    import nil.api as a
    opened = []
    monkeypatch.setattr(a.os, "startfile", lambda p: opened.append(p), raising=False)
    monkeypatch.setattr(a.subprocess, "Popen", lambda *x, **k: opened.append(x))
    api._open_path(__file__)
    assert opened == []
