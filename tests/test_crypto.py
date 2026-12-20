import pytest
from cryptography.exceptions import InvalidTag

from memory.crypto import Cipher, key_from_passphrase, new_key


def test_roundtrip_with_fresh_nonce_each_time():
    cipher = Cipher(new_key())
    first, second = cipher.encrypt(b"secret", "text"), cipher.encrypt(b"secret", "text")
    assert first != second and b"secret" not in first
    assert cipher.decrypt(first, "text") == cipher.decrypt(second, "text") == b"secret"


def test_wrong_key_purpose_or_tampering_fails():
    cipher = Cipher(new_key())
    blob = cipher.encrypt(b"secret", "text")
    for bad in (
        lambda: Cipher(new_key()).decrypt(blob, "text"),
        lambda: cipher.decrypt(blob, "vector"),
        lambda: cipher.decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), "text"),
    ):
        with pytest.raises(InvalidTag):
            bad()


def test_fingerprint_is_keyed_and_stable():
    a, b = Cipher(b"a" * 32), Cipher(b"b" * 32)
    assert a.fingerprint("x") == a.fingerprint("x") != b.fingerprint("x")


def test_passphrase_derivation_depends_on_salt():
    assert key_from_passphrase("pw", b"1" * 16, n=2**4) != key_from_passphrase(
        "pw", b"2" * 16, n=2**4
    )
