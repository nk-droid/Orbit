"""Navigation and destination rules for the server-side browser.

These checks run before navigation. The egress proxy enforces the address
rules again for every request, including redirects and subresources.
"""
import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit
from .config import BrowserError

BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan", ".intranet", ".corp")
BLOCKED_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
ALLOWED_PORTS = (80, 443)
_NUMERIC_LABEL = re.compile(r"^(0x[0-9a-f]*|[0-9]+)$", re.I)


def public_address(value):
    """True only for globally routable unicast addresses."""
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        for embedded in (ip.ipv4_mapped, ip.sixtofour, (ip.teredo or (None, None))[1]):
            if embedded is not None:
                return public_address(str(embedded))
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                                 or ip.is_reserved or ip.is_unspecified)


def ip_literal(host):
    host = host.strip("[]")
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        return True
    except ValueError:
        pass
    labels = host.rstrip(".").split(".")
    # 127.1, 2130706433, 0x7f000001 and 017700000001 are IPv4 forms browsers accept.
    return bool(labels) and _NUMERIC_LABEL.match(labels[-1]) is not None


def normal_host(host):
    host = (host or "").strip().rstrip(".").lower()
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        raise BrowserError("url_blocked", "This website address isn't valid.") from None


def host_allowed(host):
    """Name rules shared by navigation and the proxy (address class is checked separately)."""
    host = normal_host(host)
    if not host or host in BLOCKED_NAMES or host.endswith(BLOCKED_SUFFIXES):
        return False
    if "." not in host:
        return False  # single-label names resolve through local search domains
    return True


def validate_navigation(raw):
    """Return a normalised http(s) URL or raise url_blocked."""
    if not isinstance(raw, str):
        raise BrowserError("url_blocked", "Use a website address.")
    value = raw.strip()
    if not value or len(value) > 2048 or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in value):
        raise BrowserError("url_blocked", "Use a valid public website address.")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise BrowserError("url_blocked", "Use a valid public website address.") from None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise BrowserError("url_blocked", "Orbit's browser only opens public http and https websites.")
    if parts.username is not None or parts.password is not None:
        raise BrowserError("url_blocked", "Website addresses with embedded credentials aren't allowed.")
    if port is not None and port not in ALLOWED_PORTS:
        raise BrowserError("url_blocked", "Orbit's browser only uses the standard web ports.")
    if ip_literal(parts.hostname):
        raise BrowserError("url_blocked", "Use a website name, not an IP address.")
    host = normal_host(parts.hostname)
    if not host_allowed(host):
        raise BrowserError("url_blocked", "Orbit's browser can't open local or private network addresses.")
    netloc = host if port is None else f"{host}:{port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", parts.query, parts.fragment))


def origin(url):
    try:
        parts = urlsplit(url or "")
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        default = 443 if parts.scheme == "https" else 80
        port = parts.port or default
        host = normal_host(parts.hostname)
        return f"{parts.scheme}://{host}" + ("" if port == default else f":{port}")
    except (ValueError, BrowserError):
        return None
