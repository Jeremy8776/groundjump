"""Where a network address leads: this computer, the local network, or the internet.

Used to decide what a model may be sent, where a key may go, and which web pages need a yes. Pure: nothing
is looked up, so a public name that points to a private machine counts as online. Every doubt counts as
online or as private, whichever makes the caller more careful.

shortcut: a tunnel or a proxy on this computer looks like this computer, add a setting when someone uses one.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

HERE, NETWORK, ONLINE = "here", "network", "online"
_LOCAL_ENDINGS = (".local", ".lan", ".internal", ".home", ".home.arpa", ".intranet")


def host_of(url: str) -> str:
    """The host in small letters, or "" when there is none or the address is broken."""
    try:
        return (urlsplit(url).hostname or "").rstrip(".").casefold()
    except ValueError:
        return ""


def place(url: str) -> str:
    """HERE, NETWORK or ONLINE."""
    host = host_of(url)
    if host == "localhost" or host.endswith(".localhost"):
        return HERE
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        local = bool(host) and ("." not in host or host.endswith(_LOCAL_ENDINGS))
        return NETWORK if local else ONLINE
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.is_loopback:
        return HERE
    return NETWORK if ip.is_private or ip.is_link_local else ONLINE


def is_numeric(host: str) -> bool:
    """An IP address in any spelling a browser takes, such as 127.1 or 0x7f.0.0.1."""
    last = host.rpartition(".")[2]
    return ":" in host or last.isdigit() or last.startswith("0x")


def may_carry_key(url: str) -> bool:
    """A key only travels encrypted, or not at all."""
    return urlsplit(url).scheme == "https" or place(url) == HERE
