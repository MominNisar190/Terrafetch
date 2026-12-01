"""
TerraFetch – TeraShare provider adapter.

IMPORTANT – Integration Transparency Notice:
TeraShare does not provide a documented public API.
This adapter attempts to resolve public share links using HTTP HEAD/GET
requests against publicly accessible TeraShare share pages.

It will ONLY work with public, non-password-protected links.
It does NOT bypass authentication, CAPTCHA, or access controls.

If TeraShare's structure changes, this adapter raises ProviderError
rather than silently failing.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import AsyncGenerator

import httpx

import config
from providers.base import FileMetadata, ProviderBase, ProviderError
from utils.logger import get_logger
from utils.security import sanitise_filename
from utils.validators import TERASHARE_DOMAINS

log = get_logger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Patterns to extract file info from TeraShare share page HTML
_FILENAME_PATTERNS = [
    re.compile(r'<title>([^<|]+?)(?:\s*\||\s*-\s*TeraShare|</title>)', re.IGNORECASE),
    re.compile(r'"filename"\s*:\s*"([^"]+)"'),
    re.compile(r'data-filename="([^"]+)"'),
    re.compile(r'<h1[^>]*class="[^"]*filename[^"]*"[^>]*>([^<]+)</h1>', re.IGNORECASE),
]

_FILESIZE_PATTERNS = [
    re.compile(r'"filesize"\s*:\s*(\d+)'),
    re.compile(r'data-filesize="(\d+)"'),
    re.compile(r'(\d+(?:\.\d+)?)\s*(KB|MB|GB)', re.IGNORECASE),
]

_DOWNLOAD_LINK_PATTERNS = [
    re.compile(r'"download_url"\s*:\s*"(https?://[^"]+)"'),
    re.compile(r'href="(https?://[^"]+)"[^>]*>(?:Download|Direct Download)', re.IGNORECASE),
    re.compile(r'data-download-url="(https?://[^"]+)"'),
    re.compile(r'<a[^>]+id="[^"]*download[^"]*"[^>]+href="(https?://[^"]+)"', re.IGNORECASE),
]


class TeraShareProvider(ProviderBase):
    name = "terashare"
    allowed_domains = TERASHARE_DOMAINS

    def can_handle(self, url: str) -> bool:
        from utils.validators import is_valid_terashare_url
        return is_valid_terashare_url(url)

    async def get_metadata(self, url: str) -> FileMetadata:
        self.validate_url(url)

        async with httpx.AsyncClient(
            headers=_HEADERS,
            follow_redirects=True,
            timeout=30,
        ) as client:
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                html = resp.text
            except httpx.HTTPStatusError as e:
                raise ProviderError(
                    f"TeraShare returned HTTP {e.response.status_code}. "
                    "The link may be expired or private."
                )
            except httpx.RequestError as e:
                raise ProviderError(f"Network error contacting TeraShare: {e}")

        # Extract download URL
        download_url = None
        for pattern in _DOWNLOAD_LINK_PATTERNS:
            m = pattern.search(html)
            if m:
                download_url = m.group(1)
                break

        if not download_url:
            raise ProviderError(
                "Could not extract a download link from this TeraShare page. "
                "The link may be password-protected, expired, or TeraShare may have changed their page structure. "
                "TeraShare integration has known limitations and may not work for all link types."
            )

        # Validate resolved URL
        from utils.security import is_safe_url
        ok, reason = is_safe_url(download_url)
        if not ok:
            raise ProviderError(f"TeraShare returned an unsafe download URL: {reason}")

        # Extract file name
        file_name = "download"
        for pattern in _FILENAME_PATTERNS:
            m = pattern.search(html)
            if m:
                raw = m.group(1).strip()
                if raw and len(raw) < 256:
                    file_name = sanitise_filename(raw)
                    break

        # Extract file size
        file_size = 0
        for pattern in _FILESIZE_PATTERNS:
            m = pattern.search(html)
            if m:
                try:
                    if pattern.groups == 2 or len(m.groups()) == 2:
                        # Numeric + unit
                        value = float(m.group(1))
                        unit = m.group(2).upper()
                        multipliers = {"KB": 1024, "MB": 1024**2, "GB": 1024**3}
                        file_size = int(value * multipliers.get(unit, 1))
                    else:
                        file_size = int(m.group(1))
                    break
                except (ValueError, IndexError):
                    continue

        # If size still unknown, HEAD request the download URL
        if file_size == 0:
            try:
                async with httpx.AsyncClient(headers=_HEADERS, follow_redirects=True, timeout=10) as hc:
                    head = await hc.head(download_url)
                    cl = head.headers.get("content-length")
                    if cl:
                        file_size = int(cl)
            except Exception:
                pass  # Non-fatal

        mime = self._mime_from_name(file_name)
        return FileMetadata(
            file_name=file_name,
            file_size=file_size,
            download_url=download_url,
            mime_type=mime,
            provider="terashare",
        )

    async def stream_download(
        self, metadata: FileMetadata, dest_path: str
    ) -> AsyncGenerator[tuple[int, int], None]:
        downloaded = 0
        total = metadata.file_size

        async with httpx.AsyncClient(
            headers=_HEADERS,
            follow_redirects=True,
            timeout=config.DOWNLOAD_TIMEOUT,
        ) as client:
            try:
                async with client.stream("GET", metadata.download_url) as resp:
                    resp.raise_for_status()
                    content_length = resp.headers.get("content-length")
                    if content_length:
                        total = int(content_length)

                    with open(dest_path, "wb") as f:
                        async for chunk in resp.aiter_bytes(chunk_size=1024 * 512):
                            if not chunk:
                                continue
                            f.write(chunk)
                            downloaded += len(chunk)
                            yield downloaded, total

            except httpx.HTTPStatusError as e:
                raise ProviderError(f"Download failed with HTTP {e.response.status_code}.")
            except httpx.ReadTimeout:
                raise ProviderError("Download timed out.")
            except Exception as e:
                raise ProviderError(f"Download error: {e}")

    @staticmethod
    def _mime_from_name(name: str) -> str:
        ext = Path(name).suffix.lower()
        mime_map = {
            ".mp4": "video/mp4", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
            ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
            ".gif": "image/gif", ".pdf": "application/pdf",
            ".zip": "application/zip", ".rar": "application/x-rar-compressed",
            ".7z": "application/x-7z-compressed",
            ".doc": "application/msword",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        return mime_map.get(ext, "application/octet-stream")
