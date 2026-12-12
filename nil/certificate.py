"""Printable, signed erase certificate (HTML).

The signed record is embedded in the page, so the checker (ui/verify.html) can prove nobody edited it.
A signature on its own only proves "whoever holds this key wrote it", so every certificate shows the
signer's code in large type and, when a shop profile is set, the shop's name: a buyer can compare that
code with the one the shop publishes on its counter, card or website.

The QR code opens the online checker with the whole signed record inside the link, so a buyer can check
a printed certificate with a phone camera.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import time
import zlib

from . import sign

VERIFY_URL = os.environ.get("NIL_VERIFY_URL", "https://sanjaiy003.github.io/nil/verify.html")

GRADE_TEXT = {
    "VERIFIED": ("Verified erase", "Every area of the device Nil could address was erased, and the result was checked."),
    "BEST_EFFORT": ("Best-effort erase", "Every area software can reach was erased and checked. Hidden spare areas of "
                                         "flash memory may keep fragments; destroy the device physically if it held secrets."),
    "CONFIRMED": ("Reset confirmed by the person who did it", "Each step was completed and confirmed by the person "
                                                               "doing the reset. Nil could not check the device itself afterwards."),
    "FAILED": ("Not clean", "Do not sell or give away this device."),
}


def _size(n) -> str:
    if not n:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return str(n)


# --------------------------------------------------------------------------- shop profile
PROFILE_FIELDS = ("name", "address", "contact", "technician", "logo")


def profile_path() -> str:
    from . import paths
    return paths.sub("profile.json")


def load_profile() -> dict:
    try:
        p = json.load(open(profile_path(), encoding="utf-8"))
        return {k: str(p.get(k, ""))[:200000 if k == "logo" else 200] for k in PROFILE_FIELDS}
    except (OSError, ValueError):
        return {k: "" for k in PROFILE_FIELDS}


def save_profile(p: dict) -> dict:
    clean = {k: str(p.get(k, "") or "")[:200 if k != "logo" else 200000].strip() for k in PROFILE_FIELDS}
    if clean["logo"] and not re.match(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$", clean["logo"]):
        raise ValueError("The logo must be a PNG, JPEG or WebP picture.")
    os.makedirs(os.path.dirname(profile_path()), exist_ok=True)
    with open(profile_path(), "w", encoding="utf-8") as f:
        json.dump(clean, f)
    return clean


# --------------------------------------------------------------------------- record
def record_for(job: dict, meta: dict | None = None) -> dict:
    d = job["device"]
    meta = meta or {}
    prof = load_profile()
    rec = {
        "certificate_id": job["id"], "app": "Nil", "device": d.get("name", ""), "model": d.get("model", ""),
        "serial": d.get("serial", ""), "type": d.get("kind_label") or d.get("kind", ""),
        "capacity_bytes": d.get("display_size") or d.get("size"), "method": job.get("method_title") or job.get("method_used"),
        "standard": job.get("standard") or "", "result": job.get("grade"), "verification": job.get("verify_summary"),
        "notes": job.get("notes", []), "started": round(job.get("started") or 0), "finished": round(job.get("finished") or 0),
        "formatted_after": job.get("formatted") or "", "demo": bool(d.get("demo")),
        "issued_by": {k: prof[k] for k in ("name", "address", "contact") if prof.get(k)},
        "technician": (meta.get("technician") or prof.get("technician") or "")[:100],
        "customer": (meta.get("customer") or "")[:120], "asset_tag": (meta.get("asset_tag") or "")[:80],
    }
    return rec


def _qr_svg(text: str) -> str:
    try:
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2,
                          error_correction=qrcode.constants.ERROR_CORRECT_L)
        svg = img.to_string(encoding="unicode")
        return re.sub(r"<\?xml[^>]*>", "", svg)
    except Exception:
        return ""


def pack(bundle: dict) -> str:
    """The signed record, squeezed into a link: verify.html#c=..."""
    raw = zlib.compress(json.dumps(bundle, separators=(",", ":"), ensure_ascii=False).encode(), 9)[2:-4]   # raw deflate
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def render_bundle(bundle: dict) -> str:
    e = html.escape
    rec = bundle["record"]
    title, meaning = GRADE_TEXT.get(rec.get("result") or "FAILED", GRADE_TEXT["FAILED"])
    color = {"VERIFIED": "#0f5132", "BEST_EFFORT": "#7a4a00", "CONFIRMED": "#2b3f73"}.get(rec.get("result"), "#842029")
    when = time.strftime("%d %b %Y, %H:%M", time.localtime(rec.get("finished") or time.time()))
    took = max(0, (rec.get("finished") or 0) - (rec.get("started") or 0))
    rows = [("Device", rec.get("device")), ("Exact model", rec.get("model") or "—"), ("Type", rec.get("type")),
            ("Serial", rec.get("serial") or "—"), ("Capacity", _size(rec.get("capacity_bytes"))),
            ("Method", rec.get("method")), ("Standard", rec.get("standard") or "—"),
            ("Verification", rec.get("verification") or "—"), ("Completed", f"{when}, took {took // 60} min {took % 60} s")]
    if rec.get("formatted_after"):
        rows.append(("Afterwards", rec["formatted_after"]))
    for key, label in (("customer", "Customer"), ("asset_tag", "Asset tag"), ("technician", "Erased by")):
        if rec.get(key):
            rows.append((label, rec[key]))
    boot = rec.get("nil_boot_signature")
    if boot:
        rows.append(("Erased with", f"Nil Boot (session key {boot.get('key_fingerprint')}), then checked and "
                                    "countersigned by this Nil when the certificate was imported"))
    issuer = rec.get("issued_by") or {}
    logo = (bundle.get("logo") or "")
    head_left = (f'<img class="logo" src="{e(logo)}" alt="">' if logo.startswith("data:image/") else "") + \
        (f'<div class="issuer"><b>{e(issuer.get("name", ""))}</b><span>{e(issuer.get("address", ""))}</span>'
         f'<span>{e(issuer.get("contact", ""))}</span></div>' if issuer else '<div class="issuer"><b>Nil</b></div>')
    notes = "".join(f"<li>{e(n)}</li>" for n in rec.get("notes", []))
    demo = '<div class="demo">DEMO: no real device was erased</div>' if rec.get("demo") else ""
    body = "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in rows)
    fp = bundle.get("key_fingerprint")
    if bundle.get("signature"):
        link = f"{VERIFY_URL}#c={pack({k: bundle[k] for k in ('record', 'signature', 'public_key', 'key_fingerprint')})}"
        qr = _qr_svg(link)
        sig = (f'<div class="sigcode"><span>Signer code</span><b>{e(fp)}</b></div>'
               f'<p>This certificate is digitally signed. Scan the code or open it in the Nil certificate checker to '
               f'confirm nobody changed it. Then check the signer code matches the one '
               f'{e(issuer.get("name") or "the seller")} publishes: anyone can sign a certificate, but only they have this code.</p>')
    else:
        qr, sig = "", "<p>This certificate is not signed (signing wasn't available on this computer).</p>"
    payload = json.dumps({k: bundle[k] for k in ('record', 'signature', 'public_key', 'key_fingerprint')},
                         ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Erase certificate: {e(str(rec.get('device')))}</title>
<style>
body{{font:15px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif;color:#141414;background:#f4f2ee;margin:0;padding:40px}}
.sheet{{max-width:760px;margin:auto;background:#fff;padding:48px 56px;border:1px solid #ddd}}
.top{{display:flex;justify-content:space-between;align-items:flex-start;gap:24px}}
.left{{display:flex;gap:16px;align-items:center}} .logo{{max-height:56px;max-width:160px}}
.issuer b{{display:block;font-size:17px}} .issuer span{{display:block;color:#555;font-size:13px}}
.kind{{font-size:13px;color:#555;text-align:right}}
h1{{font-size:32px;margin:28px 0 4px;letter-spacing:-.02em;line-height:1.1}}
.grade{{display:inline-block;margin-top:8px;padding:6px 12px;font-weight:600;background:{color};color:#fff}}
p.meaning{{color:#555;max-width:560px}}
table{{width:100%;border-collapse:collapse;margin:24px 0}} th,td{{text-align:left;padding:9px 0;border-bottom:1px solid #eee;vertical-align:top}}
th{{width:150px;color:#777;font-weight:500}}
.foot{{display:flex;gap:28px;align-items:flex-start;border-top:1px solid #eee;padding-top:18px;font-size:13px;color:#444}}
.foot svg{{width:140px;height:140px;flex:none}}
.sigcode span{{display:block;color:#777}} .sigcode b{{font:600 20px/1.3 ui-monospace,Consolas,monospace;letter-spacing:.04em}}
ul{{color:#555}} .demo{{background:#ffe08a;padding:8px 12px;font-weight:600;margin-bottom:20px}}
.print{{display:block;margin:0 auto 16px;max-width:760px;text-align:right}}
.print button{{font:inherit;padding:8px 16px;border:1px solid #141414;background:#141414;color:#fff;cursor:pointer}}
@media print{{body{{background:#fff;padding:0}} .sheet{{border:0;padding:24px}} .print{{display:none}}}}
</style></head><body><div class="print"><button onclick="print()">Print or save as PDF</button></div>
<div class="sheet">{demo}
<div class="top"><div class="left">{head_left}</div><div class="kind">Data erasure certificate<br>ID {e(str(rec.get('certificate_id')))}</div></div>
<h1>{e(str(rec.get('device')))}</h1><div class="grade">{e(title)}</div>
<p class="meaning">{e(meaning)}</p>
<table>{body}</table>{f'<ul>{notes}</ul>' if notes else ''}
<div class="foot">{qr}<div>{sig}</div></div>
</div><script type="application/json" id="nil-record">{payload}</script></body></html>"""


def render(job: dict, meta: dict | None = None) -> str:
    bundle = sign.sign(record_for(job, meta))
    bundle["logo"] = load_profile().get("logo", "")
    return render_bundle(bundle)


def folder() -> str:
    if os.path.isdir("/media/nil-certs"):
        return "/media/nil-certs/certificates"         # Nil Boot: saved on the pen drive itself
    from . import paths
    return paths.documents("Nil Certificates")


def _name_for(rec: dict, cid: str) -> str:
    name = re.sub(r"[^A-Za-z0-9 _.-]", "", rec.get("device", "device")).strip(" .") or "device"
    return f"{time.strftime('%Y-%m-%d %H%M', time.localtime(rec.get('finished') or time.time()))} {name} {cid[:6]}.html"


def save(job: dict, meta: dict | None = None) -> str:
    out = folder()
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, _name_for({"device": job["device"].get("name", "device"), "finished": job.get("finished")}, job["id"]))
    with open(path, "w", encoding="utf-8") as f:
        f.write(render(job, meta))
    from . import paths
    paths.give_to_user(out)
    return path


def extract(html_text: str) -> dict | None:
    m = re.search(r'<script type="application/json" id="nil-record">(.*?)</script>', html_text, re.S)
    try:
        return json.loads(m.group(1).replace("<\\/", "</")) if m else None
    except ValueError:
        return None


def countersign(bundle: dict) -> dict:
    """A certificate made on Nil Boot (signed with a key that only existed during that session) is checked
    and then signed again with this PC's permanent key, keeping the original signature inside."""
    rec = dict(bundle["record"])
    rec["nil_boot_signature"] = {k: bundle.get(k) for k in ("signature", "public_key", "key_fingerprint")}
    prof = load_profile()
    rec["issued_by"] = {k: prof[k] for k in ("name", "address", "contact") if prof.get(k)} or rec.get("issued_by", {})
    out = sign.sign(rec)
    out["logo"] = prof.get("logo", "")
    return out


def history() -> list[dict]:
    """Every certificate in the certificates folder, newest first, for the History screen and CSV export."""
    out = []
    f = folder()
    if not os.path.isdir(f):
        return out
    for name in os.listdir(f):
        if not name.endswith(".html"):
            continue
        p = os.path.join(f, name)
        try:
            b = extract(open(p, encoding="utf-8").read())
        except OSError:
            continue
        if not b or "record" not in b:
            continue
        r = b["record"]
        out.append({"file": name, "path": p, "valid": sign.verify(b) if b.get("signature") else False,
                    "signer": b.get("key_fingerprint"), "mine": b.get("key_fingerprint") == sign.my_fingerprint(),
                    "device": r.get("device"), "model": r.get("model"), "serial": r.get("serial"),
                    "type": r.get("type"), "capacity_bytes": r.get("capacity_bytes"), "result": r.get("result"),
                    "method": r.get("method"), "standard": r.get("standard"), "finished": r.get("finished"),
                    "customer": r.get("customer", ""), "asset_tag": r.get("asset_tag", ""),
                    "technician": r.get("technician", ""), "id": r.get("certificate_id"), "demo": r.get("demo")})
    out.sort(key=lambda x: x.get("finished") or 0, reverse=True)
    return out


def history_csv(rows: list[dict]) -> str:
    import csv
    import io
    cols = ["finished", "device", "model", "serial", "type", "capacity_bytes", "result", "method", "standard",
            "customer", "asset_tag", "technician", "id", "signer", "valid", "file"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date"] + cols[1:])
    for r in rows:
        vals = [time.strftime("%Y-%m-%d %H:%M", time.localtime(r["finished"])) if r.get("finished") else ""]
        for c in cols[1:]:
            v = str(r.get(c, "") if r.get(c) is not None else "")
            if v[:1] in ("=", "+", "-", "@"):        # spreadsheets must not run anything from a certificate
                v = "'" + v
            vals.append(v)
        w.writerow(vals)
    return buf.getvalue()
