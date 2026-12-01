"""
TerraFetch – TeraBox provider adapter.

Uses the terabox-dl public resolver API which handles cookie/region issues.
Only works with public, non-password-protected share links.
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
from utils.validators import TERABOX_DOMAINS

log = get_logger(__name__)

# Public TeraBox resolver APIs (tried in order)
_RESOLVER_APIS = [
    "https://terabox.hnn.workers.dev/?data={surl}",
    "https://tb.samirspy.workers.dev/?data={surl}",
    "https://teraboxvideodownloader.nepcoderdevs.workers.dev/?data={surl}",
]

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
        from utils.validators import detect_provider
        return detect_provider(url) == "terabox"

    async def get_metadata(self, url: str) -> FileMetadata:
        self.validate_url(url)

        # Step 1: Resolve redirects (terasharefile.com → terabox.app etc.)
        url = await self._resolve_redirect(url)
        log.debug(f"Resolved URL: {url}")

        # Step 2: Extract surl
        surl = self._extract_surl(url)
        if not surl:
            raise ProviderError(
                "Could not extract share code from TeraBox URL. "
                "Please use a direct /s/ share link."
            )
        log.debug(f"surl: {surl}")

        # Step 3: Try resolver APIs
        metadata = await self._try_resolvers(surl, url)
        return metadata

    async def _try_resolvers(self, surl: str, original_url: str) -> FileMetadata:
        """Try multiple resolver APIs until one works."""
        last_error = "All TeraBox resolvers failed."

        async with httpx.AsyncClient(
            headers=_HEADERS,
            follow_redirects=True,
            timeout=30,
        ) as client:
            for api_template in _RESOLVER_APIS:
                api_url = api_template.format(surl=original_url)
                try:
                    resp = await client.get(api_url)
                    resp.raise_for_status()
                    data = resp.json()
                    log.debug(f"Resolver response: {data}")

                    # Different resolvers return different formats
                    result = self._parse_resolver_response(data)
                    if result:
                        return result

                except httpx.HTTPStatusError as e:
                    last_error = f"Resolver HTTP {e.response.status_code}"
                    continue
                except Exception as e:
                    last_error = str(e)
                    continue

        raise ProviderError(
            f"Could not resolve TeraBox link. {last_error}\n\n"
            "This may be due to:\n"
            "• Link expired or deleted\n"
            "• File is private or password-protected\n"
            "• TeraBox regional restriction"
        )

    @staticmethod
    def _parse_resolver_response(data: dict) -> FileMetadata | None:
        """Parse various resolver API response formats."""
        # Format 1: {ok: true, list: [{name, size, dlink}]}
        if data.get("ok") and data.get("list"):
            item = data["list"][0]
            dlink = item.get("dlink") or item.get("downloadLink") or item.get("url")
            if dlink:
                name = sanitise_filename(item.get("name") or item.get("filename") or "download")
                size = int(item.get("size") or item.get("fileSize") or 0)
                return FileMetadata(
                    file_name=name,
                    file_size=size,
                    download_url=dlink,
                    mime_type=TeraBoxProvider._mime_from_name(name),
                    provider="terabox",
                )

        # Format 2: {status: "success", download_url: "...", filename: "..."}
        if data.get("status") in ("success", "ok") or data.get("success"):
            dlink = (data.get("download_url") or data.get("dlink") or
                     data.get("downloadUrl") or data.get("url"))
            if dlink:
                name = sanitise_filename(
                    data.get("filename") or data.get("name") or data.get("file_name") or "download"
                )
                size = int(data.get("size") or data.get("fileSize") or data.get("file_size") or 0)
                return FileMetadata(
                    file_name=name,
                    file_size=size,
                    download_url=dlink,
                    mime_type=TeraBoxProvider._mime_from_name(name),
                    provider="terabox",
                )

        # Format 3: direct array response
        if isinstance(data, list) and len(data) > 0:
            item = data[0]
            dlink = item.get("dlink") or item.get("url") or item.get("download_url")
            if dlink:
                name = sanitise_filename(item.get("name") or item.get("filename") or "download")
                size = int(item.get("size") or 0)
                return FileMetadata(
                    file_name=name,
                    file_size=size,
                    download_url=dlink,
                    mime_type=TeraBoxProvider._mime_from_name(name),
                    provider="terabox",
                )

        return None

    async def stream_download(
        self, metadata: FileMetadata, dest_path: str
    ) -> AsyncGenerator[tuple[int, int], None]:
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
                raise ProviderError(f"Download failed: HTTP {e.response.status_code}")
            except httpx.ReadTimeout:
                raise ProviderError("Download timed out.")
            except Exception as e:
                raise ProviderError(f"Download error: {e}")

    @staticmethod
    async def _resolve_redirect(url: str) -> str:
        """Follow HTTP redirects to get the final URL."""
        try:
            async with httpx.AsyncClient(
                headers=_HEADERS,
                follow_redirects=True,
                timeout=15,
            ) as client:
                resp = await client.head(url)
                return str(resp.url)
        except Exception:
            return url

    @staticmethod
    def _extract_surl(url: str) -> str | None:
        """Extract short code from /s/CODE or surl=CODE."""
        m = re.search(r"/s/([A-Za-z0-9_\-]+)", url)
        if m:
            return m.group(1)
        m = re.search(r"[?&]surl=([A-Za-z0-9_\-]+)", url)
        if m:
            return m.group(1)
        return None

    @staticmethod
    def _mime_from_name(name: str) -> str:
        ext = Path(name).suffix.lower()
        mime_map = {
            ".mp4": "video/mp4", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
            ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
            ".webp": "image/webp", ".gif": "image/gif", ".pdf": "application/pdf",
            ".zip": "application/zip", ".rar": "application/x-rar-compressed",
            ".7z": "application/x-7z-compressed",
            ".doc": "application/msword",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        return mime_map.get(ext, "application/octet-stream")
