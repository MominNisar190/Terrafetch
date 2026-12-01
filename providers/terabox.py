"""
TerraFetch – TeraBox provider adapter.

IMPORTANT – Integration Transparency Notice:
TeraBox does not provide a public API for third-party downloads.
This adapter uses publicly documented HTTP behaviour of TeraBox share pages
to retrieve file metadata and direct download URLs from PUBLIC share links.

It will ONLY work with public, non-password-protected share links.
It does NOT bypass any authentication, CAPTCHA, or access control.

If TeraBox changes their page structure, the adapter will raise ProviderError
with a clear message rather than silently failing or returning wrong data.

Tested against: terabox.com public /s/ share links.
"""
from __future__ import annotations

import asyncio
import os
import re
import urllib.parse
from pathlib import Path
from typing import AsyncGenerator

import httpx

import config
from providers.base import FileMetadata, ProviderBase, ProviderError
from utils.logger import get_logger
from utils.security import sanitise_filename
from utils.validators import TERABOX_DOMAINS

log = get_logger(__name__)

# TeraBox API endpoints (reverse-engineered from public web app traffic)
_API_BASE = "https://www.terabox.com"
_SHARE_API = "/api/shorturlinfo"
_DOWNLOAD_API = "/api/download"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.terabox.com/",
}


class TeraBoxProvider(ProviderBase):
    name = "terabox"
    allowed_domains = TERABOX_DOMAINS

    def can_handle(self, url: str) -> bool:
        from utils.validators import is_valid_terabox_url, detect_provider
        # Also handle terasharefile.com which redirects to TeraBox
        return is_valid_terabox_url(url) or detect_provider(url) == "terabox"

    async def get_metadata(self, url: str) -> FileMetadata:
        self.validate_url(url)

        # Resolve redirects first (terasharefile.com → 1024tera.com)
        url = await self._resolve_redirect(url)

        # Extract short code from URL
        short_code = self._extract_short_code(url)
        if not short_code:
            raise ProviderError(
                "Could not extract share code from TeraBox URL. "
                "Make sure this is a public /s/ share link."
            )

        async with httpx.AsyncClient(
            headers=_HEADERS,
            follow_redirects=True,
            timeout=30,
        ) as client:
            # Step 1: get share info
            try:
                resp = await client.get(
                    f"{_API_BASE}{_SHARE_API}",
                    params={"shorturl": short_code, "root": "1"},
                )
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPStatusError as e:
                raise ProviderError(f"TeraBox API returned HTTP {e.response.status_code}.")
            except httpx.RequestError as e:
                raise ProviderError(f"Network error contacting TeraBox: {e}")
            except Exception as e:
                raise ProviderError(f"Unexpected error from TeraBox: {e}")

            errno = data.get("errno", -1)
            if errno != 0:
                msg = {
                    2: "The TeraBox link has expired or been deleted.",
                    -6: "TeraBox returned an authentication error. The link may be private.",
                    -1: "TeraBox returned an unknown error. The link may be private or password-protected.",
                }.get(errno, f"TeraBox API error code {errno}.")
                raise ProviderError(msg)

            file_list = data.get("list", [])
            if not file_list:
                raise ProviderError("No files found in this TeraBox share link.")

            # Take the first file (folder shares not fully supported yet)
            file_info = file_list[0]
            file_name = sanitise_filename(file_info.get("server_filename", "download"))
            file_size = int(file_info.get("size", 0))
            fs_id = file_info.get("fs_id")
            share_id = data.get("shareid")
            share_uk = data.get("uk")
            sign = data.get("sign")
            timestamp = data.get("timestamp")

            if not all([fs_id, share_id, share_uk, sign, timestamp]):
                raise ProviderError(
                    "TeraBox returned incomplete metadata. "
                    "This link may require a password or be otherwise restricted."
                )

            # Step 2: get direct download URL
            try:
                dl_resp = await client.get(
                    f"{_API_BASE}{_DOWNLOAD_API}",
                    params={
                        "shareid": share_id,
                        "uk": share_uk,
                        "sign": sign,
                        "timestamp": timestamp,
                        "fs_id": fs_id,
                    },
                )
                dl_resp.raise_for_status()
                dl_data = dl_resp.json()
            except httpx.HTTPStatusError as e:
                raise ProviderError(f"TeraBox download API returned HTTP {e.response.status_code}.")
            except Exception as e:
                raise ProviderError(f"Could not fetch TeraBox download URL: {e}")

            dl_errno = dl_data.get("errno", -1)
            if dl_errno != 0:
                raise ProviderError(f"TeraBox download API error {dl_errno}. The file may not be publicly accessible.")

            dlink = dl_data.get("dlink")
            if not dlink:
                raise ProviderError(
                    "TeraBox did not return a download link. "
                    "This provider integration has limitations with some link types."
                )

            # Validate the resolved download URL
            from utils.security import is_safe_url
            ok, reason = is_safe_url(dlink)
            if not ok:
                raise ProviderError(f"TeraBox returned an unsafe download URL: {reason}")

            # Detect MIME type from extension
            mime = self._mime_from_name(file_name)

            return FileMetadata(
                file_name=file_name,
                file_size=file_size,
                download_url=dlink,
                mime_type=mime,
                provider="terabox",
            )

    async def stream_download(
        self, metadata: FileMetadata, dest_path: str
    ) -> AsyncGenerator[tuple[int, int], None]:
        """Stream file to dest_path, yielding (downloaded, total) progress."""
        downloaded = 0
        total = metadata.file_size

        async with httpx.AsyncClient(
            headers={**_HEADERS, "Referer": "https://www.terabox.com/"},
            follow_redirects=True,
            timeout=config.DOWNLOAD_TIMEOUT,
        ) as client:
            try:
                async with client.stream("GET", metadata.download_url) as resp:
                    resp.raise_for_status()
                    # Update total from Content-Length if available
                    content_length = resp.headers.get("content-length")
                    if content_length:
                        total = int(content_length)

                    with open(dest_path, "wb") as f:
                        async for chunk in resp.aiter_bytes(chunk_size=1024 * 512):  # 512 KB
                            if not chunk:
                                continue
                            f.write(chunk)
                            downloaded += len(chunk)
                            yield downloaded, total

            except httpx.HTTPStatusError as e:
                raise ProviderError(f"Download failed with HTTP {e.response.status_code}.")
            except httpx.ReadTimeout:
                raise ProviderError("Download timed out. The file may be too large or the connection is slow.")
            except Exception as e:
                raise ProviderError(f"Download error: {e}")

    @staticmethod
    async def _resolve_redirect(url: str) -> str:
        """Follow redirects to get the final TeraBox URL."""
        try:
            async with httpx.AsyncClient(
                headers=_HEADERS,
                follow_redirects=True,
                timeout=15,
            ) as client:
                resp = await client.head(url)
                final_url = str(resp.url)
                log.debug(f"Redirect resolved: {url} → {final_url}")
                return final_url
        except Exception:
            return url  # Return original if redirect fails

    @staticmethod
    def _extract_short_code(url: str) -> str | None:
        """Extract the short code from a TeraBox /s/ URL or surl= param."""
        # Standard /s/CODE format
        match = re.search(r"/s/([A-Za-z0-9_\-]+)", url)
        if match:
            return match.group(1)
        # surl=CODE format (from sharing/link redirects)
        match = re.search(r"[?&]surl=([A-Za-z0-9_\-]+)", url)
        if match:
            return match.group(1)
        return None

    @staticmethod
    def _mime_from_name(name: str) -> str:
        ext = Path(name).suffix.lower()
        mime_map = {
            ".mp4": "video/mp4", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
            ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
            ".gif": "image/gif",
            ".pdf": "application/pdf",
            ".zip": "application/zip", ".rar": "application/x-rar-compressed",
            ".7z": "application/x-7z-compressed",
            ".doc": "application/msword",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xls": "application/vnd.ms-excel",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }
        return mime_map.get(ext, "application/octet-stream")
