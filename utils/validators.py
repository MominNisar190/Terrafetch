"""
TerraFetch – Input validation helpers.

Domain classification:
  terasharefile.com  → TeraBox (redirects to 1024tera.com)
  terashare.co/.me   → TeraShare (separate platform, HTML scraping)
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


# ── TeraBox domains ───────────────────────────────────────────────────────────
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
    "1024terabox.com",
    "terabox.app",
    # terasharefile.com redirects to 1024tera.com — it is a TeraBox link
    "terasharefile.com",
]

# ── TeraShare domains ─────────────────────────────────────────────────────────
# NOTE: terasharefile.com is intentionally NOT here — it's a TeraBox redirect.
TERASHARE_DOMAINS = [
    "terashare.co",
    "terashare.me",
    "terashare.app",
    "terashare.net",
    "terashare.org",
    "terashare.io",
]

# ── URL patterns ──────────────────────────────────────────────────────────────

# TeraBox: /s/CODE  or  /sharing/link?surl=CODE
_TERABOX_SHARE_PATTERN = re.compile(
    r"https?://(?:[a-z0-9\-]+\.)?(?:terabox|1024tera|teraboxapp|nephobox|"
    r"4funbox|mirrobox|momerybox|tibibox|dubox|terasharefile|1024terabox)"
    r"\.(?:com|co|me|app)/(?:s/[A-Za-z0-9_\-]+|sharing/link\?.*surl=[A-Za-z0-9_\-]+)",
    re.IGNORECASE,
)

# TeraShare: /f/CODE  or  /s/CODE  or  /d/CODE  or  /share/CODE
# terashare.co, terashare.me only (not terasharefile.com)
_TERASHARE_SHARE_PATTERN = re.compile(
    r"https?://(?:[a-z0-9\-]+\.)?terashare"
    r"\.(?:co|me|app|net|org|io)/(?:f|s|d|share|dl)/([A-Za-z0-9_\-]+)",
    re.IGNORECASE,
)

_KEY_PATTERN = re.compile(r"^TF-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
_UTR_PATTERN = re.compile(r"^[A-Za-z0-9]{12,22}$")


def detect_provider(url: str) -> str | None:
    """
    Return 'terabox', 'terashare', or None.
    terasharefile.com → 'terabox' (it redirects to 1024tera.com)
    terashare.co/me   → 'terashare'
    """
    try:
        hostname = (urlparse(url).hostname or "").lower()
    except Exception:
        return None

    # Strip www. prefix for matching
    clean = hostname.lstrip("www.")

    for domain in TERABOX_DOMAINS:
        d = domain.lstrip("www.")
        if clean == d or clean.endswith("." + d):
            return "terabox"

    for domain in TERASHARE_DOMAINS:
        d = domain.lstrip("www.")
        if clean == d or clean.endswith("." + d):
            return "terashare"

    return None


def is_valid_terabox_url(url: str) -> bool:
    """True if `url` is a recognized TeraBox public share link."""
    # Pattern match first
    if _TERABOX_SHARE_PATTERN.search(url):
        return True
    # Fallback: domain match (catches redirect chains, e.g. terabox.app/s/X)
    return detect_provider(url) == "terabox"


def is_valid_terashare_url(url: str) -> bool:
    """True if `url` is a recognized TeraShare public share link."""
    return bool(_TERASHARE_SHARE_PATTERN.search(url))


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
