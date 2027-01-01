"""Where this program's outgoing requests may go (audit S1).

Checking a URL before requesting it is not enough: the server can redirect. Every connection,
including one made for a redirect, starts by resolving a host name, so the destination is checked
there, for the thread that is making a guarded request:

- the resolved addresses must all be public (no loopback, private, link-local or reserved ones);
- for captions, the host must also be YouTube's and the port 443.

Limits: through a proxy, names are resolved by the proxy, so only the first and the final URL can
be checked; and programs started by yt-dlp (FFmpeg, for a few formats) are not covered.
"""
from __future__ import annotations

import ipaddress
import socket
import threading
import urllib.request
from contextlib import contextmanager
from urllib.parse import urlsplit

_rules = threading.local()
_resolve = socket.getaddrinfo


class BlockedDestination(OSError):
    def __init__(self, host: str, why: str):
        super().__init__(f"Refused to connect to {host}: {why}")
        self.host = host


def is_youtube(host: str) -> bool:
    host = host.lower().rstrip(".")
    return host == "youtube.com" or host.endswith(".youtube.com")


def allowed_url(url: str) -> bool:
    """An https URL of YouTube, without credentials or an unusual port."""
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and is_youtube(parts.hostname or "") and parts.port in (None, 443)
                and not parts.username and not parts.password)
    except ValueError:
        return False


def _is_public(address: str) -> bool:
    return ipaddress.ip_address(address.split("%")[0]).is_global


def _proxy_hosts() -> set[str]:
    found = set()
    for value in urllib.request.getproxies().values():
        try:
            host = urlsplit(value if "://" in value else f"//{value}").hostname
        except ValueError:
            continue
        if host:
            found.add(host.lower())
    return found


def _guarded(host, port, *args, **kwargs):
    youtube_only = getattr(_rules, "youtube_only", None)
    if youtube_only is None:
        return _resolve(host, port, *args, **kwargs)
    name = (host.decode("latin-1") if isinstance(host, bytes) else host or "").lower().rstrip(".")
    if name in _rules.proxies:
        return _resolve(host, port, *args, **kwargs)
    if youtube_only and not (str(port) == "443" and is_youtube(name)):
        raise BlockedDestination(name, "captions may only come from YouTube over https")
    results = _resolve(host, port, *args, **kwargs)
    if not all(_is_public(result[4][0]) for result in results):
        raise BlockedDestination(name, "it resolves to a private or local address")
    return results


socket.getaddrinfo = _guarded


@contextmanager
def guarded(youtube_only: bool = False):
    """Apply the rules to every connection this thread opens inside the block."""
    previous = getattr(_rules, "youtube_only", None), getattr(_rules, "proxies", set())
    _rules.youtube_only, _rules.proxies = youtube_only, _proxy_hosts()
    try:
        yield
    finally:
        _rules.youtube_only, _rules.proxies = previous
