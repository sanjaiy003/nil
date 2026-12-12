import base64
import json
import os

import pytest

from nil import sign, tools, update


def _key():
    from cryptography.hazmat.primitives import serialization
    return serialization.load_pem_private_key(open("/home/claude/nil-release/release-key.pem", "rb").read(), None)


needs_key = pytest.mark.skipif(not os.path.exists("/home/claude/nil-release/release-key.pem"), reason="release key not here")


@needs_key
def test_signed_manifest_is_accepted_and_changed_one_is_refused():
    doc = {"version": "9.9.9", "notes": "", "exe": {"url": "https://x/Nil.exe", "sha256": "ab" * 32, "size": 1}}
    doc["signature"] = base64.urlsafe_b64encode(_key().sign(sign.canonical(doc))).decode().rstrip("=")
    assert update.verify_manifest(doc)["version"] == "9.9.9"
    bad = json.loads(json.dumps(doc))
    bad["exe"]["url"] = "https://evil/Nil.exe"
    with pytest.raises(Exception):
        update.verify_manifest(bad)
    with pytest.raises(Exception):
        update.verify_manifest({k: v for k, v in doc.items() if k != "signature"})


def test_version_compare():
    assert update.newer("0.4.1", "0.4.0") and update.newer("0.10.0", "0.9.9") and not update.newer("0.4.0", "0.4.0")
    assert update.newer("v1.0", "0.9")


def test_swap_in_replaces_and_keeps_old(tmp_path):
    cur, new = tmp_path / "Nil.exe", tmp_path / "Nil-0.5.exe"
    cur.write_bytes(b"old")
    new.write_bytes(b"new")
    update.swap_in(str(new), str(cur))
    assert cur.read_bytes() == b"new" and (tmp_path / "Nil.old.exe").read_bytes() == b"old"
    update.clean_old(str(cur))
    assert not (tmp_path / "Nil.old.exe").exists()


def _own_tool(root, key, rel, content=b"x"):
    from nil import tools
    folder = root / key
    p = folder.joinpath(*rel.split("/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    tools._write_stamp(str(folder), url="u", version="1")
    tools._checked.clear()
    return p


def test_tools_prefer_nils_own_folder(tmp_path, monkeypatch):
    own, bundled = tmp_path / "own", tmp_path / "bundled"
    monkeypatch.setattr(tools, "home", lambda: str(own))
    monkeypatch.setattr(tools, "_bundled", lambda: str(bundled))
    monkeypatch.setattr(tools.shutil, "which", lambda n: None)
    rel = tools.PROVIDES["android"]["adb"]
    assert tools.find("adb") is None
    b = bundled.joinpath("android", *rel.split("/"))
    b.parent.mkdir(parents=True)
    b.write_text("")
    assert tools.find("adb").startswith(str(bundled))
    _own_tool(own, "android", rel)
    assert tools.find("adb").startswith(str(own))
    st = tools.status()
    assert st["android"]["ready"] and not st["iphone"]["ready"]


def test_a_planted_file_in_the_tools_folder_gets_it_thrown_away(tmp_path, monkeypatch):
    own = tmp_path / "own"
    monkeypatch.setattr(tools, "home", lambda: str(own))
    monkeypatch.setattr(tools, "_bundled", lambda: str(tmp_path / "none"))
    monkeypatch.setattr(tools.shutil, "which", lambda n: None)
    rel = tools.PROVIDES["android"]["adb"]
    p = _own_tool(own, "android", rel)
    (p.parent / "version.dll").write_bytes(b"evil")          # what a normal user might plant
    assert tools.find("adb") is None and not (own / "android").exists()
    p = _own_tool(own, "android", rel)
    p.write_bytes(b"changed")                                # or change a file Nil installed
    assert tools.find("adb") is None


def test_tool_update_must_match_signed_checksum(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "home", lambda: str(tmp_path))
    monkeypatch.setattr(tools, "_bundled", lambda: str(tmp_path / "none"))      # this computer may have adb already
    monkeypatch.setattr(tools.shutil, "which", lambda n: None)
    monkeypatch.setattr(tools, "_get", lambda *a, **k: b"not what was signed")
    tools.apply_manifest({f"android-{tools.PLAT}": {"url": "https://x/pt.zip", "sha256": "0" * 64}})
    assert not (tmp_path / "android").exists()
    assert "Couldn't update" in tools.status()["android"].get("error", "")


def test_planted_update_file_is_never_used(tmp_path, monkeypatch):
    import hashlib, sys as _sys
    if not os.path.exists("/home/claude/nil-release/release-key.pem"):
        pytest.skip("release key not here")
    monkeypatch.setattr(update, "data_dir", lambda: str(tmp_path))
    cur = tmp_path / "Nil.exe"
    cur.write_bytes(b"genuine")
    (tmp_path / "Nil-9.9.9.exe").write_bytes(b"ATTACKER")
    real = b"real update"
    doc = {"version": "9.9.9", "notes": "", "exe": {"url": "https://x/Nil.exe", "sha256": hashlib.sha256(real).hexdigest(), "size": 11}}
    doc["signature"] = base64.urlsafe_b64encode(_key().sign(sign.canonical(doc))).decode().rstrip("=")

    class R:
        def __init__(self, b): self.b = b; self.i = 0
        def read(self, n=-1):
            out = self.b[self.i:self.i + (n if n > 0 else len(self.b))]; self.i += len(out); return out
        def __enter__(self): return self
        def __exit__(self, *a): pass
    monkeypatch.setattr(update, "_get", lambda url, timeout=30: json.dumps(doc).encode())
    monkeypatch.setattr(update.urllib.request, "urlopen", lambda *a, **k: R(b"ATTACKER, served this time"))
    monkeypatch.setattr(update, "PLATFORM", "windows")
    monkeypatch.setattr(_sys, "frozen", True, raising=False)
    monkeypatch.setattr(_sys, "executable", str(cur))
    monkeypatch.setattr(update.tools if hasattr(update, "tools") else tools, "apply_manifest", lambda e: None)
    update.state["installed"] = None
    update.check("0.4.0")
    assert cur.read_bytes() == b"genuine" and "checksum" in update.state["error"]
