import os

from nil import diskmgmt, macdisk, wipe

LISTING = {
    "WholeDisks": ["disk0", "disk4", "disk6", "disk8"],
    "AllDisksAndPartitions": [
        {"DeviceIdentifier": "disk0", "Content": "GUID_partition_scheme", "Partitions": [
            {"DeviceIdentifier": "disk0s1", "Content": "Apple_APFS_ISC", "Size": 524288000},
            {"DeviceIdentifier": "disk0s2", "Content": "Apple_APFS", "Size": 494384795648}]},
        {"DeviceIdentifier": "disk4", "Content": "FDisk_partition_scheme", "Partitions": [
            {"DeviceIdentifier": "disk4s1", "Content": "Windows_FAT_32", "VolumeName": "RAVI", "MountPoint": "/Volumes/RAVI", "Size": 32000000000}]},
        {"DeviceIdentifier": "disk6", "Content": "GUID_partition_scheme", "Partitions": [
            {"DeviceIdentifier": "disk6s1", "Content": "EFI", "Size": 209715200},
            {"DeviceIdentifier": "disk6s2", "Content": "Microsoft Basic Data", "VolumeName": "BACKUP", "MountPoint": "/Volumes/BACKUP", "Size": 999000000000}]},
        {"DeviceIdentifier": "disk8", "Content": "", "Partitions": []},
    ],
}
INFOS = {
    "disk0": {"BusProtocol": "Apple Fabric", "SolidState": True, "Internal": True, "TotalSize": 500277792768, "MediaName": "APPLE SSD AP0512Z", "VirtualOrPhysical": "Physical"},
    "disk4": {"BusProtocol": "USB", "SolidState": False, "Internal": False, "TotalSize": 32015679488, "MediaName": "Cruzer Blade", "Removable": True, "VirtualOrPhysical": "Physical"},
    "disk6": {"BusProtocol": "SATA", "SolidState": False, "Internal": False, "TotalSize": 1000204886016, "MediaName": "WDC WD10EZEX-08WN4A0", "VirtualOrPhysical": "Physical"},
    "disk8": {"BusProtocol": "Disk Image", "TotalSize": 100000000, "VirtualOrPhysical": "Virtual"},
}
PROFILER = {"SPUSBDataType": [{"_items": [{"_name": "Cruzer Blade", "serial_num": "4C530001230811", "Media": [{"bsd_name": "disk4"}],
                                           "bsd_name": "disk4"}]}],
            "SPSerialATADataType": [{"_items": [{"_items": [{"device_model": "WDC WD10EZEX-08WN4A0", "device_serial": "WD-WCC6Y4KJ7", "bsd_name": "disk6", "device_revision": "01.01A01"}]}]}]}


def test_mac_drives_detected_and_mac_itself_protected():
    serials = macdisk.serials_from_profiler(PROFILER)
    assert serials["disk4"]["serial"] == "4C530001230811" and serials["disk6"]["serial"] == "WD-WCC6Y4KJ7"
    ds = {d["number"]: d for d in macdisk.from_raw(LISTING, INFOS, serials, {"disk0"})}
    assert set(ds) == {"disk0", "disk4", "disk6"}                    # the disk image is ignored
    assert ds["disk0"]["protected"] and ds["disk0"]["kind"] == "nvme"
    assert ds["disk4"]["kind"] == "usb" and ds["disk4"]["path"] == "/dev/rdisk4" and ds["disk4"]["removable"]
    assert ds["disk6"]["kind"] == "hdd" and ds["disk6"]["serial"] == "WD-WCC6Y4KJ7"
    assert ds["disk6"]["volumes"] == [{"letter": "", "label": "BACKUP", "fs": "exFAT/FAT", "size": 999000000000, "used": None, "mount": "/Volumes/BACKUP"}]


def test_mac_never_promises_firmware_erase():
    ssd = {"kind": "nvme", "bus": "THUNDERBOLT"}
    p = wipe.plan_for(ssd, "mac")
    assert p["grade"] == "BEST_EFFORT" and [m["id"] for m in p["methods"]] == ["overwrite", "overwrite_random"]
    assert wipe.plan_for({"kind": "ssd", "bus": "SATA"}, "mac")["why"] == wipe.WHY["mac_flash"]
    assert wipe.plan_for({"kind": "hdd", "bus": "SATA"}, "mac")["grade"] == "VERIFIED"


def test_mac_format_refuses_ntfs():
    import pytest
    with pytest.raises(ValueError):
        macdisk.format_disk({"node": "/dev/disk4", "size": 32 * 10**9}, "NTFS", "USB")


def test_linux_volumes_know_where_they_are_mounted():
    from nil import devices
    raw = {"blockdevices": [{"name": "sdb", "type": "disk", "tran": "usb", "rota": False, "vendor": "SanDisk", "model": "Cruzer_Blade",
                             "serial": "4C53", "size": 32015679488, "rm": True, "children": [
                                 {"name": "sdb1", "label": "RAVI", "fstype": "vfat", "size": 32000000000, "fsused": 1000,
                                  "mountpoints": ["/media/ravi/RAVI"]}]}]}
    d = devices.linux_from_raw(raw)[0]
    assert d["volumes"][0]["mount"] == "/media/ravi/RAVI" and not d["protected"]


def test_partition_rules_on_mac_and_linux(monkeypatch):
    monkeypatch.setattr(diskmgmt, "SYSTEM", "Darwin")
    layout = {"style": "GPT", "size": 10**12, "segments": [{"kind": "part", "number": 1, "offset": 1 << 20, "size": 5 * 10**11,
                                                             "fs": "exFAT", "label": "X", "min_size": 1, "mount": "/Volumes/X"},
                                                            {"kind": "free", "offset": 5 * 10**11, "size": 4 * 10**11}]}
    out = diskmgmt.decorate(layout, {"protected": ""})
    can = out["segments"][0]["can"]
    assert can["format"] is True and can["shrink"].startswith("Not available on a Mac") and "Windows" in can["letter"]
