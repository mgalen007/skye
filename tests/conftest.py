"""Test-suite guardrails: no test may spend API credits or touch the network."""

import ipaddress
import socket

import pytest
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
