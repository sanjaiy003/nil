"""Works out the exact model and storage type of a drive from everything the OS reports.

Pure functions, no OS calls, so every rule is unit-tested.

Windows gives three partly overlapping views of each disk:
  Get-PhysicalDisk  BusType, MediaType (SSD/HDD/Unspecified), SpindleSpeed, Model
  Get-Disk          IsBoot/IsSystem, Model
  Win32_DiskDrive   PNPDeviceID (holds the real USB vendor/product), Model, InterfaceType
None is reliable alone: USB sticks report MediaType "Unspecified", card readers call
themselves "Generic STORAGE DEVICE", SpindleSpeed is 0 on SSDs but "unknown" on many USB
bridges. So each signal adds evidence, and the result carries a confidence:

  sure     two or more independent signals agree
  likely   one solid signal, nothing contradicting it
  unknown  signals missing or contradicting -> the user is asked to choose
"""
from __future__ import annotations

import re

UNKNOWN_SPEED = (None, 4294967295, -1)

GENERIC = re.compile(r"\b(generic|usb\s*disk|mass\s*storage|storage\s*device|flash\s*disk|disk\s*device|"
                     r"usb\s*device|ut\d{3}|single\s*flash|multi[- ]?card|udisk|usb\s*drive)\b", re.I)
CARD = re.compile(r"\b(sd|sdhc|sdxc|micro\s*sd|mmc|card|reader|cf|ms[- ]?pro|xd)\b", re.I)
SSD_HINT = re.compile(r"\b(ssd|nvme|evo|qvo|mx500|bx500|a400|sa400|nv[1-3]|sn[578]\d0|kc\d{4}|"
                      r"extreme\s*pro\s*portable)|\b(p[1-5]|t[579]|8[67]0|9[89]0)\b", re.I)
HDD_HINT = re.compile(r"\b(hdd|st\d{3,}|wd\d{2,}[a-z]{2}|barracuda|ironwolf|skyhawk|hgst|hts\d+|"
                      r"mq0\d|dt01|elements|my\s*passport|expansion|backup\s*plus)", re.I)

# ---------------------------------------------------------------------------- model name

def _clean(s: str | None) -> str:
    s = (s or "").replace("_", " ").strip()
    s = re.sub(r"\s+(USB|SCSI|ATA)\s+Device$", "", s, flags=re.I)
    return re.sub(r"\s{2,}", " ", s).strip()


def pnp_vendor_product(pnp: str | None) -> tuple[str, str]:
    """USBSTOR\\DISK&VEN_SANDISK&PROD_CRUZER_BLADE&REV_1.00\\... -> ('SanDisk', 'Cruzer Blade')."""
    m = re.search(r"VEN_([^&\\]*)&PROD_([^&\\]*)", pnp or "", re.I)
    if not m:
        return "", ""
    fix = {"SANDISK": "SanDisk", "KINGSTON": "Kingston", "SAMSUNG": "Samsung", "TOSHIBA": "Toshiba",
           "HP": "HP", "WD": "WD", "SEAGATE": "Seagate", "TRANSCND": "Transcend", "TRANSCEND": "Transcend",
           "JETFLASH": "JetFlash", "HPUSB": "HP", "LEXAR": "Lexar", "PNY": "PNY", "SONY": "Sony",
           "MOSER": "Moser Baer", "JMICRON": "JMicron", "REALTEK": "Realtek", "GENESYS": "Genesys", "STRONTIU": "Strontium", "CRUCIAL": "Crucial", "SEJIN": "Sejin"}

    def nice(x: str) -> str:
        x = _clean(x)
        return " ".join(fix.get(w.upper(), w if any(c.islower() for c in w) or len(w) <= 3 else w.title())
                        for w in x.split())
    return nice(m.group(1)), nice(m.group(2))


def pnp_names(pnp: str | None) -> str:
    """Only the vendor and product part of a PNP id. The serial number must never be pattern-matched:
    a pen drive with serial 'ST1290…' would otherwise look like a Seagate hard drive."""
    v, p = pnp_vendor_product(pnp)
    return f"{v} {p}".strip()


SSHD_HINT = re.compile(r"\b(sshd|firecuda.*sshd|st\d+dx\d+|st\d+lx\d+|momentus\s*xt|hybrid)", re.I)


def best_model(phys_model: str, disk_model: str, wmi_model: str, pnp: str) -> tuple[str, list[str]]:
    candidates = [_clean(x) for x in (phys_model, disk_model, wmi_model) if _clean(x)]
    named = next((c for c in candidates if not GENERIC.search(c)), "")
    vendor, product = pnp_vendor_product(pnp)
    if named:
        if vendor and not named.lower().startswith(vendor.lower()) and vendor.lower() not in ("usb", "generic"):
            named = f"{vendor} {named}"
        return named, []
    if vendor or product:
        good_product = product if product and not GENERIC.search(product) else ""
        bridge = vendor.lower() in ("jmicron", "realtek", "genesys", "asmedia", "via", "initio", "norelsys")
        if bridge and not good_product:
            return f"External drive ({vendor} adapter)", [
                f"The drive only identifies its USB adapter chip ({vendor}), not the drive inside"]
        joined = " ".join(x for x in (vendor, good_product) if x and not GENERIC.search(x)).strip()
        if joined:
            return joined, ["Drive reported a generic name; model taken from its USB vendor/product ID"]
    return (candidates[0] if candidates else "Unnamed drive"), ["Drive only reports a generic name"]


def _cap(digits: str, tb_style: bool) -> str:
    n = int(digits)
    if tb_style and n < 100:          # WD10EZEX -> 1 TB, WD20 -> 2 TB
        return f"{n / 10:g} TB"
    return f"{n / 1000:g} TB" if n >= 1000 else f"{n} GB"


FAMILIES = [
    (r"^CT(\d+)(MX500|BX500|P1|P2|P3|P5|P3PLUS|P5PLUS|T500|T700)SSD", lambda m: f"Crucial {m[2].replace('PLUS', ' Plus')} {_cap(m[1], False)}"),
    (r"^(?:WDC )?WDS(\d+)G\dB0", lambda m: f"WD Blue SSD {_cap(m[1], False)}"),
    (r"^(?:WDC )?WDS(\d+)G\dX0", lambda m: f"WD Black SSD {_cap(m[1], False)}"),
    (r"^(?:WDC )?WDS(\d+)G\dG0", lambda m: f"WD Green SSD {_cap(m[1], False)}"),
    (r"^(?:WDC )?WD(\d+)(EZEX|EZRZ|EZAZ|SPZX|LPCX|SPCX)", lambda m: f"WD Blue {_cap(m[1], True)}"),
    (r"^(?:WDC )?WD(\d+)(PURZ|PURX)", lambda m: f"WD Purple {_cap(m[1], True)}"),
    (r"^(?:WDC )?WD(\d+)(EFRX|EFAX|EFZX|EFPX)", lambda m: f"WD Red {_cap(m[1], True)}"),
    (r"^KINGSTON S?NV(\d)S?(\d+)G", lambda m: f"Kingston NV{m[1]} {_cap(m[2], False)}"),
    (r"^KINGSTON SA400S37(\d+)G", lambda m: f"Kingston A400 {_cap(m[1], False)}"),
    (r"^KINGSTON SKC(\d)\d{2}S?\d*(\d{3,4})G", lambda m: f"Kingston KC{m[1]}000 {_cap(m[2], False)}"),
    (r"^ST(\d+)DM\d+", lambda m: f"Seagate BarraCuda {_cap(m[1], False)}"),
    (r"^ST(\d+)LM\d+", lambda m: f"Seagate laptop drive {_cap(m[1], False)}"),
    (r"^ST(\d+)(VX|NE|NM|VN)\d+", lambda m: f"Seagate {m[2]} {_cap(m[1], False)}"),
    (r"^SAMSUNG MZ[A-Z0-9]+", lambda m: "Samsung SSD"),
    (r"^TOSHIBA (DT01ACA|MQ0\dABF|HDWD)(\d+)", lambda m: f"Toshiba {m[1]} hard drive"),
]


def friendly_name(model: str) -> str:
    """'CT250MX500SSD1' -> 'Crucial MX500 250 GB'. Unknown codes are returned unchanged."""
    code = (model or "").strip().upper()
    for pat, fmt in FAMILIES:
        m = re.match(pat, code)
        if m:
            return fmt(m)
    return model


# ---------------------------------------------------------------------------- type

def classify(bus: str, media: str, spindle, size: int, names: str) -> dict:
    """Return {kind, confidence, evidence}. kind is None when unknown."""
    bus, media = (bus or "").upper(), (media or "").upper()
    ev: list[str] = []
    spins = spindle not in UNKNOWN_SPEED and isinstance(spindle, int) and spindle > 0
    no_motor = spindle == 0

    def out(kind, conf):
        return {"kind": kind, "confidence": conf, "evidence": ev}

    if bus == "NVME":
        ev.append("Connected over NVMe (PCIe) — only SSDs use this")
        return out("nvme", "sure")

    if bus in ("SD", "MMC"):
        ev.append("Connected through the built-in SD/MMC slot")
        return out("sd", "sure")

    if bus == "USB":
        ev.append("Connected by USB")
        if media == "SSD" or (no_motor and SSD_HINT.search(names)):
            ev.append("Reports flash storage inside a USB enclosure (portable SSD)")
            ev.append("Firmware erase commands don't pass through most USB adapters")
            return out("ssd", "likely")
        if SSHD_HINT.search(names):
            ev.append("Model is a hybrid drive (hard disk with a flash cache)")
            return out("ssd", "likely")
        if media == "HDD" or spins or HDD_HINT.search(names):
            if spins:
                ev.append(f"Spinning motor reported ({spindle:,} RPM)")
            elif media == "HDD":
                ev.append("Windows reports a hard disk mechanism")
            else:
                ev.append("Model name matches an external hard drive")
            return out("hdd", "sure" if (spins and media == "HDD") else "likely")
        if CARD.search(names):
            ev.append("Name identifies a memory card reader")
            return out("sd", "likely")
        if SSD_HINT.search(names):
            ev.append("Model name matches a portable SSD")
            return out("ssd", "likely")
        if size >= 300 * 10**9:
            ev.append(f"No drive type reported, and {size / 1e9:,.0f} GB is large for a pen drive")
            ev.append("Could be an external hard drive or SSD — please choose")
            return out(None, "unknown")
        ev.append("No disk mechanism reported and a pen-drive-sized capacity")
        return out("usb", "likely")

    if bus in ("SATA", "ATA", "SAS", "RAID", "SCSI", ""):
        if bus:
            ev.append(f"Connected over {bus}")
        if SSHD_HINT.search(names):
            ev.append("Model is a hybrid drive (hard disk with a flash cache), so it's treated as flash")
            return out("ssd", "likely")
        ssd_votes = (media == "SSD") + no_motor + bool(SSD_HINT.search(names))
        hdd_votes = (media == "HDD") + spins + bool(HDD_HINT.search(names))
        if media == "SSD":
            ev.append("Windows reports solid-state media")
        if media == "HDD":
            ev.append("Windows reports a hard disk mechanism")
        if no_motor:
            ev.append("No spinning motor (0 RPM)")
        if spins:
            ev.append(f"Spinning motor reported ({spindle:,} RPM)")
        if ssd_votes and hdd_votes:
            ev.append("Signals disagree — please choose")
            return out(None, "unknown")
        if ssd_votes:
            if SSD_HINT.search(names) and media != "SSD" and not no_motor:
                ev.append("Model name matches a known SSD")
            return out("ssd", "sure" if ssd_votes >= 2 else "likely")
        if hdd_votes:
            if HDD_HINT.search(names) and media != "HDD" and not spins:
                ev.append("Model name matches a known hard drive")
            return out("hdd", "sure" if hdd_votes >= 2 else "likely")
        ev.append("Drive doesn't report what kind it is")
        return out(None, "unknown")

    ev.append(f"Unusual connection type: {bus}")
    return out(None, "unknown")


# ---------------------------------------------------------------------------- phones

IPHONE = {
    "iPhone10,1": "iPhone 8", "iPhone10,4": "iPhone 8", "iPhone10,2": "iPhone 8 Plus", "iPhone10,5": "iPhone 8 Plus",
    "iPhone10,3": "iPhone X", "iPhone10,6": "iPhone X", "iPhone11,2": "iPhone XS", "iPhone11,4": "iPhone XS Max",
    "iPhone11,6": "iPhone XS Max", "iPhone11,8": "iPhone XR", "iPhone12,1": "iPhone 11", "iPhone12,3": "iPhone 11 Pro",
    "iPhone12,5": "iPhone 11 Pro Max", "iPhone12,8": "iPhone SE (2nd gen)", "iPhone13,1": "iPhone 12 mini",
    "iPhone13,2": "iPhone 12", "iPhone13,3": "iPhone 12 Pro", "iPhone13,4": "iPhone 12 Pro Max",
    "iPhone14,4": "iPhone 13 mini", "iPhone14,5": "iPhone 13", "iPhone14,2": "iPhone 13 Pro",
    "iPhone14,3": "iPhone 13 Pro Max", "iPhone14,6": "iPhone SE (3rd gen)", "iPhone14,7": "iPhone 14",
    "iPhone14,8": "iPhone 14 Plus", "iPhone15,2": "iPhone 14 Pro", "iPhone15,3": "iPhone 14 Pro Max",
    "iPhone15,4": "iPhone 15", "iPhone15,5": "iPhone 15 Plus", "iPhone16,1": "iPhone 15 Pro",
    "iPhone16,2": "iPhone 15 Pro Max", "iPhone17,3": "iPhone 16", "iPhone17,4": "iPhone 16 Plus",
    "iPhone17,1": "iPhone 16 Pro", "iPhone17,2": "iPhone 16 Pro Max", "iPhone17,5": "iPhone 16e",
}


def iphone_name(product_type: str, fallback: str = "") -> str:
    return IPHONE.get(product_type or "", fallback or product_type or "iPhone")


def android_name(props: dict) -> str:
    """Prefer the marketing name ('Redmi Note 12') over the code ('23021RAAEG')."""
    brand = (props.get("ro.product.brand") or props.get("ro.product.manufacturer") or "").strip()
    for key in ("ro.product.marketname", "ro.config.marketing_name", "ro.product.vendor.marketname",
                "ro.vendor.product.display", "ro.product.odm.marketname"):
        v = (props.get(key) or "").strip()
        if v:
            return v if brand.lower() in v.lower() else f"{brand.title()} {v}".strip()
    model = (props.get("ro.product.model") or "Android phone").strip()
    return model if brand.lower() in model.lower() else f"{brand.title()} {model}".strip()


def phone_storage(sys_block: str) -> str:
    """`ls /sys/block` -> 'UFS' (sda...), 'eMMC' (mmcblk0) or ''."""
    names = sys_block.split()
    if any(n.startswith("sd") for n in names):
        return "UFS"
    if any(n.startswith("mmcblk") for n in names):
        return "eMMC"
    return ""


def human_size(n: int) -> str:
    if n >= 10**12:
        v = n / 10**12
        return f"{v:.0f} TB" if v >= 10 or abs(v - round(v)) < 0.05 else f"{v:.1f} TB"
    return f"{n / 10**9:.0f} GB"


def name_with_real_capacity(name: str, size: int) -> str:
    """A decoded name says the capacity the model code promises; trust the drive's real size if they disagree."""
    m = re.search(r"(\d+(?:\.\d+)?) (GB|TB)$", name)
    if not m or not size:
        return name
    claimed = float(m.group(1)) * (10**12 if m.group(2) == "TB" else 10**9)
    return name if abs(claimed - size) <= 0.12 * claimed else name[:m.start()] + human_size(size)
