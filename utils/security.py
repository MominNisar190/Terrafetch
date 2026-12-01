"""
TerraFetch – Security utilities.
URL validation, SSRF protection, key hashing, signature verification.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
import socket
from urllib.parse import urlparse

from utils.logger import get_logger

log = get_logger(__name__)

# ── Blocked private / metadata IP ranges ─────────────────────────────────────
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),   # link-local / AWS metadata
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]

# Allowed URL schemes for download links
_ALLOWED_SCHEMES = {"https"}


def is_safe_url(url: str) -> tuple[bool, str]:
    """
    Return (True, "") if the URL passes all safety checks,
    or (False, reason) if it should be blocked.
    """
    try:
        parsed = urlparse(url)
    except Exception:
        return False, "URL could not be parsed."

    if parsed.scheme not in _ALLOWED_SCHEMES:
        return False, f"URL scheme '{parsed.scheme}' is not allowed. Only HTTPS links are accepted."

    hostname = parsed.hostname
    if not hostname:
        return False, "URL has no hostname."

    # Block cloud metadata endpoints
    blocked_hostnames = {
        "metadata.google.internal",
        "169.254.169.254",
        "metadata.azure.com",
        "instance-data",
    }
    if hostname.lower() in blocked_hostnames:
        return False, "URL targets a cloud metadata endpoint."

    # Resolve hostname and check all IPs
    try:
        _, _, addr_list = socket.gethostbyname_ex(hostname)
    except socket.gaierror:
        return False, f"Hostname '{hostname}' could not be resolved."

    for addr_str in addr_list:
        try:
            addr = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        for net in _BLOCKED_NETWORKS:
            if addr in net:
                return False, f"URL resolves to a private/reserved IP address ({addr_str})."

    return True, ""


def is_provider_url(url: str, allowed_domains: list[str]) -> bool:
    """Check that a URL belongs to one of the allowed provider domains."""
    try:
        hostname = urlparse(url).hostname or ""
    except Exception:
        return False
    hostname = hostname.lower()
    return any(hostname == d or hostname.endswith("." + d) for d in allowed_domains)


# ── Key hashing ───────────────────────────────────────────────────────────────

def hash_key(plaintext_key: str) -> str:
    """SHA-256 hash of a verification key (hex string)."""
    return hashlib.sha256(plaintext_key.encode("utf-8")).hexdigest()


def generate_verification_key() -> str:
    """
    Generate a cryptographically secure verification key.
    Format: TF-XXXX-XXXX-XXXX  (each segment: uppercase alphanumeric)
    """
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # Excludes I, O, 0, 1 (ambiguous)
    segments = []
    for _ in range(3):
        segment = "".join(secrets.choice(alphabet) for _ in range(4))
        segments.append(segment)
    return "TF-" + "-".join(segments)


def generate_keys_batch(count: int) -> list[str]:
    """Generate `count` unique verification keys."""
    keys: set[str] = set()
    while len(keys) < count:
        keys.add(generate_verification_key())
    return list(keys)


# ── Payment signature verification ────────────────────────────────────────────

def verify_razorpay_signature(
    order_id: str, payment_id: str, signature: str, secret: str
) -> bool:
    """Verify Razorpay payment signature using HMAC-SHA256."""
    message = f"{order_id}|{payment_id}"
    expected = hmac.new(
        key=secret.encode("utf-8"),
        msg=message.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()
    try:
        return hmac.compare_digest(expected, signature)
    except TypeError:
        return False


def verify_razorpay_webhook_signature(
    payload_body: bytes, signature: str, webhook_secret: str
) -> bool:
    """Verify Razorpay webhook signature."""
    expected = hmac.new(
        key=webhook_secret.encode("utf-8"),
        msg=payload_body,
        digestmod=hashlib.sha256,
    ).hexdigest()
    try:
        return hmac.compare_digest(expected, signature)
    except TypeError:
        return False


# ── Input sanitisation ────────────────────────────────────────────────────────

def sanitise_filename(name: str) -> str:
    """Remove characters unsafe for filesystem paths, prevent path traversal."""
    import os
    # Take only the final component – strip any directory traversal
    name = os.path.basename(name.replace("\\", "/").replace("..", "_"))
    # Keep alphanumerics, dots, hyphens, underscores, spaces
    safe = re.sub(r"[^\w\s.\-]", "_", name)
    # Collapse repeated underscores/spaces
    safe = re.sub(r"[_\s]+", "_", safe).strip("_. ")
    return safe or "download"


def mask_token(token: str) -> str:
    """Mask all but the first 6 characters of a sensitive token for logging."""
    if len(token) <= 6:
        return "***"
    return token[:6] + "***"
