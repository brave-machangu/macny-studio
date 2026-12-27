"""Agent identity: Ed25519 key pairs via the `cryptography` library (no custom crypto).

Private keys live only in files under ``keys_dir`` (mode 0600, directory 0700, gitignored).
They are never stored in the database, returned by the API or logged. ``KeyStore`` loads a
private key only to sign, and the key objects are not part of any response schema.
"""

import base64
import hashlib
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def public_key_b64(public_key: Ed25519PublicKey) -> str:
    raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def fingerprint(public_key_b64_value: str) -> str:
    """Short, human-comparable identifier of a public key: SHA-256, first 16 bytes, hex pairs."""
    digest = hashlib.sha256(base64.b64decode(public_key_b64_value)).hexdigest()[:32]
    return ":".join(digest[i : i + 4] for i in range(0, 32, 4))


def verify(public_key_b64_value: str, message: bytes, signature_b64: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64_value))
        key.verify(base64.b64decode(signature_b64, validate=True), message)
    except (InvalidSignature, ValueError):
        return False
    return True


class KeyStore:
    """File-backed store of agent private keys, keyed by agent handle."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def __repr__(self) -> str:
        return f"KeyStore(dir={self._dir!s})"

    def _path(self, handle: str) -> Path:
        safe = "".join(c for c in handle.lower() if c.isalnum() or c in "-_")
        return self._dir / f"{safe}.pem"

    def has(self, handle: str) -> bool:
        return self._path(handle).exists()

    def create(self, handle: str) -> str:
        """Generate and persist a new key; return its public key (base64). Never overwrites."""
        self._dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self._dir, 0o700)
        path = self._path(handle)
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(pem)
        return public_key_b64(key.public_key())

    def _load(self, handle: str) -> Ed25519PrivateKey:
        key = serialization.load_pem_private_key(self._path(handle).read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise TypeError("stored key is not Ed25519")
        return key

    def public_key(self, handle: str) -> str:
        return public_key_b64(self._load(handle).public_key())

    def sign(self, handle: str, message: bytes) -> str:
        return base64.b64encode(self._load(handle).sign(message)).decode()
