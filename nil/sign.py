"""Tamper-evident certificates.

Each Nil install has its own Ed25519 key. Every certificate carries the wipe record, the signature
and the public key. Changing a single character of the record breaks the signature, which the
checker page (ui/verify.html) shows. The key fingerprint tells you *which* Nil install signed it:
a shop can print its fingerprint so customers can match it.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform

SYSTEM = platform.system()


BOOT = os.path.isdir("/media/nil-certs")
_session_key = None


def key_dir() -> str:
    from . import paths
    return paths.keys()


def _migrate_old_key() -> None:
    """Versions before 0.5 kept the key in Nil's data folder where every user could read it."""
    from . import paths
    old = os.path.join(paths.root(), "signing-key.pem")
    new = os.path.join(key_dir(), "signing-key.pem")
    if os.path.exists(old) and not os.path.exists(new):
        os.makedirs(key_dir(), exist_ok=True)
        os.replace(old, new)
        paths.private_file(new)
    elif os.path.exists(old):
        os.remove(old)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def canonical(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _key():
    """This install's signing key.

    On Nil Boot the key exists only in memory for this session: anyone could copy a key stored on the
    pen drive. Its certificates get this PC's permanent signature when you import them into Nil."""
    global _session_key
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if BOOT:
        if _session_key is None:
            _session_key = Ed25519PrivateKey.generate()
        return _session_key
    from . import paths
    _migrate_old_key()
    path = os.path.join(key_dir(), "signing-key.pem")
    if os.path.exists(path):
        return serialization.load_pem_private_key(open(path, "rb").read(), None)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    k = Ed25519PrivateKey.generate()
    with paths.fresh_file(path) as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()))
    paths.private_file(path)
    return k


def my_fingerprint() -> str | None:
    try:
        from cryptography.hazmat.primitives import serialization
        return fingerprint(_key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
    except Exception:
        return None


def fingerprint(pub_raw: bytes) -> str:
    h = hashlib.sha256(pub_raw).hexdigest().upper()[:16]
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def sign(record: dict) -> dict:
    """Returns {record, signature, public_key, key_fingerprint}; signature is None if signing is unavailable."""
    try:
        from cryptography.hazmat.primitives import serialization
        k = _key()
        pub = k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return {"record": record, "signature": _b64(k.sign(canonical(record))), "public_key": _b64(pub),
                "key_fingerprint": fingerprint(pub)}
    except Exception:
        return {"record": record, "signature": None, "public_key": None, "key_fingerprint": None}


def verify(bundle: dict) -> bool:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    pad = lambda s: s + "=" * (-len(s) % 4)
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(pad(bundle["public_key"])))
        raw = base64.urlsafe_b64decode(pad(bundle["public_key"]))
        pub.verify(base64.urlsafe_b64decode(pad(bundle["signature"])), canonical(bundle["record"]))
        # the printed code must belong to this key, or a forger could show someone else's code
        return bundle.get("key_fingerprint") in (None, fingerprint(raw))
    except Exception:
        return False
