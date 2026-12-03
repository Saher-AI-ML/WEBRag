import socket

import pytest

from src.url_safety import UnsafeURLError, validate_url


def _resolved(ip):
    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 80))]


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254",
    "0.0.0.0", "224.0.0.1",
])
def test_blocks_private_or_reserved_ip(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: _resolved(ip))
    with pytest.raises(UnsafeURLError):
        validate_url("http://example.test/path")


def test_blocks_ipv6_loopback(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET6, socket.SOCK_STREAM,
                                  socket.IPPROTO_TCP, "", ("::1", 80, 0, 0))],
    )
    with pytest.raises(UnsafeURLError):
        validate_url("http://example.test/")


@pytest.mark.parametrize("url", ["ftp://example.test/file", "file:///etc/passwd", "https:///no-host"])
def test_blocks_unsupported_or_malformed_urls(url):
    with pytest.raises(UnsafeURLError):
        validate_url(url)


def test_allows_public_site(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: _resolved("93.184.216.34"))
    assert validate_url("https://example.com") == "https://example.com"
