import socket

import keyring
import pytest

from agent.core import skye


def test_dns_is_blocked():
    with pytest.raises(RuntimeError, match="blocked"):
        socket.getaddrinfo("example.com", 443)


def test_outbound_connect_is_blocked():
    with pytest.raises(RuntimeError, match="blocked"), socket.socket() as s:
        s.connect(("93.184.216.34", 80))


async def test_real_model_requests_are_refused(tmp_path):
    """Without a FunctionModel override, running the agent must fail before any request."""
    with pytest.raises(RuntimeError, match="not allowed"):
        await skye.run("hi")


def test_keychain_is_faked():
    assert type(keyring.get_keyring()).__name__ == "FakeKeyring"
