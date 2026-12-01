"""
TerraFetch – Input validation helpers.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


TERABOX_DOMAINS = [
    "terabox.com",
    "1024tera.com",
    "teraboxapp.com",
    "nephobox.com",
    "4funbox.co",
    "mirrobox.com",
    "momerybox.com",
    "tibibox.com",
    "dubox.com",
    "box.dubox.com",
    "terasharefile.com",   # redirects to 1024tera.com (TeraBox)
    "www.terasharefile.com",
]

TERASHARE_DOMAINS = [
    "terashare.co",
    "terashare.me",
    "terasharefile.com",
    "terashare.app",
    "terashare.net",
    "terashare.org",
    "terashare.io",
]

_TERABOX_SHARE_PATTERN = re.compile(
    r"https?://(?:[a-z0-9\-]+\.)?(?:terabox|1024tera|teraboxapp|nephobox|"
    r"4funbox|mirrobox|momerybox|tibibox|dubox|terasharefile)"
    r"\.(?:com|co|me)/(?:s|sharing/link)\??/?([A-Za-z0-9_\-=&]+)",
    re.IGNORECASE,
)

_TERASHARE_SHARE_PATTERN = re.compile(
    r"https?://(?:[a-z0-9\-]+\.)?(?:terashare(?:file)?)"
    r"\.(?:co|me|com|app|net|org|io)/(?:f|s|d)/([A-Za-z0-9_\-]+)",
    re.IGNORECASE,
)

_KEY_PATTERN = re.compile(r"^TF-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")

_UTR_PATTERN = re.compile(r"^[A-Za-z0-9]{12,22}$")


def detect_provider(url: str) -> str | None:
    """Return 'terabox', 'terashare', or None."""
    try:
        hostname = (urlparse(url).hostname or "").lower()
    except Exception:
        return None

    for domain in TERABOX_DOMAINS:
        if hostname == domain or hostname.endswith("." + domain):
            return "terabox"
    for domain in TERASHARE_DOMAINS:
        if hostname == domain or hostname.endswith("." + domain):
            return "terashare"
    return None


def is_valid_terabox_url(url: str) -> bool:
    return bool(_TERABOX_SHARE_PATTERN.match(url))


def is_valid_terashare_url(url: str) -> bool:
    return bool(_TERASHARE_SHARE_PATTERN.match(url))


def is_valid_provider_url(url: str) -> bool:
    return is_valid_terabox_url(url) or is_valid_terashare_url(url)


def is_valid_verification_key(key: str) -> bool:
    return bool(_KEY_PATTERN.match(key.upper().strip()))


def is_valid_utr(utr: str) -> bool:
    return bool(_UTR_PATTERN.match(utr.strip()))


def is_valid_telegram_id(value: str) -> bool:
    return value.lstrip("-").isdigit()


def normalise_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url
