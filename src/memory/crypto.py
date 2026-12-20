"""Authenticated encryption for data at rest: AES-256-GCM with keys derived from a master key."""

import hashlib
import hmac
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

KEY_BYTES = 32
NONCE_BYTES = 12
SCRYPT_N = 2**15


def _subkey(master: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=KEY_BYTES, salt=None, info=info).derive(master)


def new_key() -> bytes:
    return os.urandom(KEY_BYTES)


def key_from_passphrase(passphrase: str, salt: bytes, n: int = SCRYPT_N) -> bytes:
    return Scrypt(salt=salt, length=KEY_BYTES, n=n, r=8, p=1).derive(passphrase.encode())


class Cipher:
    """`purpose` is authenticated, so e.g. a vector can't be swapped in where text is expected."""

    def __init__(self, master_key: bytes):
        self._aead = AESGCM(_subkey(master_key, b"skye encrypt v1"))
        self._mac_key = _subkey(master_key, b"skye fingerprint v1")

    def encrypt(self, data: bytes, purpose: str) -> bytes:
        nonce = os.urandom(NONCE_BYTES)  # must never repeat under one key
        return nonce + self._aead.encrypt(nonce, data, purpose.encode())

    def decrypt(self, blob: bytes, purpose: str) -> bytes:
        """Raises cryptography.exceptions.InvalidTag on a wrong key or tampered data."""
        return self._aead.decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], purpose.encode())

    def fingerprint(self, text: str) -> str:
        """Keyed hash used to spot duplicates without storing or revealing the text."""
        return hmac.new(self._mac_key, text.encode(), hashlib.sha256).hexdigest()
