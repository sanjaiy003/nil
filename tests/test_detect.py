import os
os.environ["NIL_DEMO_DELAY"] = "0"

import time

from nil import detect
from nil.api import Api
from nil.devices import windows_from_raw


def one(phys, wmi=None, boot=False):
    phys = {"DeviceId": "1", **phys}
    raw = {"phys": [phys], "disks": [{"Number": 1, "IsBoot": boot, "IsSystem": boot}]}
    if wmi:
        raw["wmi"] = [{"Index": 1, **wmi}]
    return windows_from_raw(raw)[0]


def test_nvme_is_sure():
    d = one({"Model": "Samsung SSD 980 PRO 1TB", "BusType": "NVMe", "MediaType": "SSD", "SpindleSpeed": 0, "Size": 10**12})
    assert d["kind"] == "nvme" and d["confidence"] == "sure"


def test_sata_hdd_two_signals_is_sure_and_named():
    d = one({"Model": "WDC WD20EZAZ-00GGJB0", "BusType": "SATA", "MediaType": "HDD", "SpindleSpeed": 5400, "Size": 2 * 10**12})
    assert d["kind"] == "hdd" and d["confidence"] == "sure"
    assert d["name"] == "WD Blue 2 TB" and d["model"] == "WDC WD20EZAZ-00GGJB0"


def test_sata_ssd_from_model_code_when_windows_says_unspecified():
    d = one({"Model": "KINGSTON SA400S37480G", "BusType": "SATA", "MediaType": "Unspecified",
             "SpindleSpeed": 4294967295, "Size": 480 * 10**9})
    assert d["kind"] == "ssd" and d["confidence"] == "likely"
    assert d["name"] == "Kingston A400 480 GB"


def test_conflicting_signals_ask_the_user():
    d = one({"Model": "Mystery Disk", "BusType": "SATA", "MediaType": "SSD", "SpindleSpeed": 7200, "Size": 10**12})
    assert d["kind"] is None and d["confidence"] == "unknown"


def test_pen_drive_named_from_usb_id():
    d = one({"Model": "USB DISK", "FriendlyName": "USB DISK", "BusType": "USB", "MediaType": "Unspecified",
             "SpindleSpeed": 4294967295, "Size": 16 * 10**9},
            {"Model": "USB DISK USB Device", "PNPDeviceID": "USBSTOR\\DISK&VEN_HP&PROD_V236W&REV_1100\\X&0"})
    assert d["kind"] == "usb" and d["name"] == "HP V236W"
    assert any("vendor/product" in e for e in d["evidence"])


def test_usb_reported_as_scsi_is_corrected_by_pnp_id():
    d = one({"Model": "Cruzer Blade", "BusType": "SCSI", "MediaType": "Unspecified", "Size": 32 * 10**9},
            {"Model": "SanDisk Cruzer Blade USB Device", "PNPDeviceID": "USBSTOR\\DISK&VEN_SANDISK&PROD_CRUZER_BLADE&REV_1.00\\1&0"})
    assert d["bus"] == "USB" and d["kind"] == "usb" and d["name"].startswith("SanDisk")


def test_card_reader():
    d = one({"Model": "SD/MMC", "FriendlyName": "Generic- SD/MMC", "BusType": "USB", "MediaType": "Unspecified", "Size": 64 * 10**9},
            {"Model": "Generic- SD/MMC USB Device", "PNPDeviceID": "USBSTOR\\DISK&VEN_GENERIC-&PROD_SD/MMC&REV_1.00\\1&0"})
    assert d["kind"] == "sd"


def test_portable_ssd_over_usb_is_not_sanitize_capable():
    d = one({"Model": "Samsung PSSD T7", "BusType": "USB", "MediaType": "SSD", "SpindleSpeed": 0, "Size": 10**12})
    assert d["kind"] == "ssd"  # firmware sanitize doesn't pass through USB bridges


def test_external_hdd_with_motor():
    d = one({"Model": "WD Elements 25A3", "BusType": "USB", "MediaType": "HDD", "SpindleSpeed": 5400, "Size": 2 * 10**12})
    assert d["kind"] == "hdd" and d["confidence"] == "sure"


def test_big_generic_usb_is_unknown():
    d = one({"Model": "Generic External", "BusType": "USB", "MediaType": "Unspecified", "Size": 10**12},
            {"PNPDeviceID": "USBSTOR\\DISK&VEN_JMICRON&PROD_GENERIC&REV_0508\\1&0"})
    assert d["kind"] is None and "JMicron" in d["name"]


def test_system_disk_flag():
    d = one({"Model": "KINGSTON SNV2S1000G", "BusType": "NVMe", "MediaType": "SSD", "Size": 10**12}, boot=True)
    assert d["is_system"] and d["name"] == "Kingston NV2 1 TB"


def test_phone_names():
    assert detect.iphone_name("iPhone14,5") == "iPhone 13"
    assert detect.android_name({"ro.product.brand": "Redmi", "ro.product.marketname": "Redmi Note 12",
                                "ro.product.model": "23021RAAEG"}) == "Redmi Note 12"
    assert detect.android_name({"ro.product.manufacturer": "samsung", "ro.product.model": "SM-A155F"}) == "Samsung SM-A155F"
    assert detect.phone_storage("loop0 sda sdb zram0") == "UFS"
    assert detect.phone_storage("mmcblk0 mmcblk0rpmb") == "eMMC"


def wait(api, j):
    while api.job(j)["state"] == "running":
        time.sleep(0.05)
    return api.job(j)


def test_unknown_drive_must_be_chosen_and_hdd_choice_is_not_overclaimed():
    api = Api(demo=True)
    d = next(x for x in api.drives()["drives"] if x["kind"] is None)
    assert d["plan"] is None
    assert "Choose" in api.start_wipe(d["id"], "overwrite", d["confirm"])["error"]
    api.set_kind(d["id"], "hdd")
    d = next(x for x in api.drives()["drives"] if x["id"] == d["id"])
    assert d["chosen_by_user"] and d["plan"]["grade"] == "BEST_EFFORT"
    s = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    assert s["grade"] == "BEST_EFFORT" and any("couldn't confirm" in n for n in s["notes"])


def test_flash_drive_relabelled_as_hdd_stays_best_effort():
    api = Api(demo=True)
    d = next(x for x in api.drives()["drives"] if x["kind"] == "usb")
    api.set_kind(d["id"], "hdd")
    d = next(x for x in api.drives()["drives"] if x["id"] == d["id"])
    s = wait(api, api.start_wipe(d["id"], "overwrite", d["confirm"])["job"])
    assert s["grade"] == "BEST_EFFORT"
