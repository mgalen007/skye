"""Test-suite guardrails: no test may spend API credits, touch the network or the keychain."""

import ipaddress
import socket

import keyring
import pytest
from keyring.backend import KeyringBackend
from pydantic_ai import models

# Any attempt to hit a real model raises instead of calling the provider.
models.ALLOW_MODEL_REQUESTS = False

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _is_loopback(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode()
    if host in _LOOPBACK:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class FakeKeyring(KeyringBackend):
    """In-memory keychain, so tests never read or write the real one."""

    priority = 1

    def __init__(self):
        self.entries = {}

    def get_password(self, service, username):
        return self.entries.get((service, username))

    def set_password(self, service, username, password):
        self.entries[service, username] = password

    def delete_password(self, service, username):
        del self.entries[service, username]


@pytest.fixture(autouse=True)
def fake_keyring():
    previous = keyring.get_keyring()
    fake = FakeKeyring()
    keyring.set_keyring(fake)
    yield fake
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    """Allow loopback only (asyncio itself uses loopback sockets on Windows)."""
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def guarded_connect(self, address):
        if isinstance(address, tuple) and not _is_loopback(address[0]):
            raise RuntimeError(f"Network access blocked in tests: {address[0]}")
        return real_connect(self, address)

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host is not None and not _is_loopback(host):
            raise RuntimeError(f"DNS lookup blocked in tests: {host}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
