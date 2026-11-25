"""Navigation and destination rules for the server-side browser.

These checks run before navigation. The egress proxy enforces the address
rules again for every request, including redirects and subresources.
"""
import ipaddress
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit
from .config import BrowserError

BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan", ".intranet", ".corp")
BLOCKED_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
ALLOWED_PORTS = (80, 443)
_NUMERIC_LABEL = re.compile(r"^(0x[0-9a-f]*|[0-9]+)$", re.I)


_DOTS = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": ".", "\u2024": "."})
_SITE_LOCAL = ipaddress.ip_network("fec0::/10")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
_V4_COMPATIBLE = ipaddress.ip_network("::/96")
_SHARED = ipaddress.ip_network("100.64.0.0/10")
def public_address(value):
    """True only for globally routable unicast addresses. IPv6 forms that carry an IPv4 address (mapped, compatible, NAT64,
    6to4, Teredo) are public only when that IPv4 address is; site-local fec0::/10 never is."""
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except (ValueError, AttributeError):
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _SITE_LOCAL or ip in _NAT64_LOCAL: return False
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is None and (ip in _NAT64 or ip in _V4_COMPATIBLE): embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None: return public_address(str(embedded))
    elif ip in _SHARED:
        return False
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                                 or ip.is_reserved or ip.is_unspecified)
def fold_host(host):
    """NFKC, then the ideographic and fullwidth dots to '.', so 127。0。0。1 is read the way the browser reads it."""
    return unicodedata.normalize("NFKC", host or "").translate(_DOTS)
def ip_literal(host):
    host = fold_host(host).strip("[]")
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        return True
    except ValueError:
        pass
    labels = host.rstrip(".").split(".")
    # 127.1, 2130706433, 0x7f000001 and 017700000001 are IPv4 forms browsers accept.
    return bool(labels) and _NUMERIC_LABEL.match(labels[-1]) is not None
def normal_host(host):
    host = fold_host((host or "").strip()).rstrip(".").lower()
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
    host = normal_host(parts.hostname)
    if ip_literal(parts.hostname) or ip_literal(host):
        raise BrowserError("url_blocked", "Use a website name, not an IP address.")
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
