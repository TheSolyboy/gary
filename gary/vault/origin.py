"""Website origins for saved logins: scheme, host and port, nothing else.

A login is saved for one origin. It may be used on a page whose origin is exactly that, or
the matching ``www.`` / bare host of a registrable domain with the same scheme and port. Other
subdomains, other ports, http vs https, IP addresses and internationalised lookalikes keep
exact matching. HTTPS only, except loopback addresses for local testing.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


class OriginError(ValueError):
    pass


LOOPBACK_HOSTS = {"localhost"}


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def _loopback(host: str) -> bool:
    if host in LOOPBACK_HOSTS or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def normalise(text: str) -> str:
    """``https://www.example.com/uk/?x#y`` -> ``https://www.example.com``. A bare domain gets
    https. Raises OriginError with a line the owner can act on."""
    raw = text.strip()
    if not raw:
        raise OriginError("Enter the website, like example.com or https://example.com.")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise OriginError("The website must start with https://.")
    try:
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise OriginError("The website's port isn't a number.") from exc
    if not host:
        raise OriginError("The website has no host name.")
    try:
        ascii_host = host.encode("idna").decode("ascii") if not _is_ip(host) else host
    except UnicodeError as exc:
        raise OriginError("The website's name isn't valid.") from exc
    if scheme == "http" and not _loopback(ascii_host):
        raise OriginError("Saved logins need https, except on this computer (localhost).")
    default = 443 if scheme == "https" else 80
    shown_host = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    suffix = f":{port}" if port and port != default else ""
    return f"{scheme}://{shown_host}{suffix}"


def _split(origin: str) -> tuple[str, str, int]:
    parts = urlsplit(origin)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port or (443 if scheme == "https" else 80)
    return scheme, host, port


def matches(saved: str, page: str) -> bool:
    """Whether a login saved for ``saved`` may be filled on a page at ``page`` (a full URL or
    an origin)."""
    try:
        page_origin = normalise(page) if "://" in page else page
    except OriginError:
        return False
    s_scheme, s_host, s_port = _split(saved)
    p_scheme, p_host, p_port = _split(page_origin)
    if (s_scheme, s_port) != (p_scheme, p_port) or not s_host or not p_host:
        return False
    try:
        p_host = p_host.encode("idna").decode("ascii") if not _is_ip(p_host) else p_host
    except UnicodeError:
        return False
    if s_host == p_host:
        return True
    if _is_ip(s_host) or _is_ip(p_host) or _loopback(s_host):
        return False
    # the www and bare form of one registrable name (example.com <-> www.example.com), and no
    # deeper: a.www.example.com, www.www.example.com and login.example.com stay apart
    bare_s = s_host[4:] if s_host.startswith("www.") else s_host
    bare_p = p_host[4:] if p_host.startswith("www.") else p_host
    if bare_s != bare_p or bare_s.startswith("www."):
        return False
    return "." in bare_s
