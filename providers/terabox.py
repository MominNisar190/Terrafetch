"""
TerraFetch – TeraBox provider adapter.

Uses TeraBox session cookie (ndus) for authenticated API calls.
Without a valid cookie, TeraBox blocks download link generation from cloud IPs.

Setup: Get your 'ndus' cookie from terabox.com (browser DevTools → Application → Cookies)
       Add to Railway Variables: TERABOX_COOKIE=your_ndus_value
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import AsyncGenerator
from urllib.parse import urlparse, parse_qs

import httpx

import config
from providers.base import FileMetadata, ProviderBase, ProviderError
from utils.logger import get_logger
from utils.security import sanitise_filename
from utils.validators import TERABOX_DOMAINS

log = get_logger(__name__)

# All known TeraBox API domains — try each one
_API_DOMAINS = [
    "www.terabox.app",
    "www.terabox.com",
    "www.1024tera.com",
    "www.teraboxapp.com",
]

_SHARE_API    = "/api/shorturlinfo"
_DOWNLOAD_API = "/api/download"

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


def _get_cookie() -> str:
    """Get TeraBox cookie from environment."""
    import os
    cookie = os.getenv("TERABOX_COOKIE", "").strip()
    return cookie


def _build_headers(domain: str, cookie: str) -> dict:
    base_cookie = f"ndus={cookie}" if cookie and not cookie.startswith("ndus=") else cookie
    return {
        "User-Agent": _UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"https://{domain}/",
        "Cookie": base_cookie,
        "X-Requested-With": "XMLHttpRequest",
    }


class TeraBoxProvider(ProviderBase):
    name = "terabox"
    allowed_domains = TERABOX_DOMAINS

    def can_handle(self, url: str) -> bool:
        from utils.validators import detect_provider
        return detect_provider(url) == "terabox"

    async def get_metadata(self, url: str) -> FileMetadata:
        self.validate_url(url)

        # Resolve redirects first
        resolved_url = await self._resolve_redirect(url)
        log.debug(f"Resolved: {url} → {resolved_url}")

        # Extract surl
        surl = self._extract_surl(resolved_url) or self._extract_surl(url)
        if not surl:
            raise ProviderError(
                "Could not extract share code from TeraBox URL. "
                "Please use a direct /s/ share link."
            )

        cookie = _get_cookie()
        last_error = "Unknown error"

        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=30,
        ) as client:
            for domain in _API_DOMAINS:
                try:
                    headers = _build_headers(domain, cookie)

                    # Get share info
                    info_resp = await client.get(
                        f"https://{domain}{_SHARE_API}",
                        params={"shorturl": surl, "root": "1"},
                        headers=headers,
                    )
                    info_resp.raise_for_status()
                    info = info_resp.json()
                    log.debug(f"[{domain}] shorturlinfo errno={info.get('errno')}")

                    errno = info.get("errno", -1)
                    if errno != 0:
                        last_error = {
                            2:      "Link expired or deleted.",
                            -6:     "Authentication required. Add TERABOX_COOKIE to Railway variables.",
                            400210: "Verification required. TERABOX_COOKIE may be expired.",
                            460030: "Regional restriction. Try a different domain.",
                        }.get(errno, f"API error code {errno}.")
                        continue  # Try next domain

                    file_list = info.get("list", [])
                    if not file_list:
                        last_error = "No files in this share link."
                        continue

                    file_info = file_list[0]
                    file_name  = sanitise_filename(file_info.get("server_filename", "download"))
                    file_size  = int(file_info.get("size", 0))
                    fs_id      = file_info.get("fs_id")
                    share_id   = info.get("shareid")
                    uk         = info.get("uk")
                    sign       = info.get("sign")
                    timestamp  = info.get("timestamp")

                    if not all([fs_id, share_id, uk, sign, timestamp]):
                        last_error = "Incomplete metadata from API."
                        continue

                    # Get download link
                    dl_resp = await client.get(
                        f"https://{domain}{_DOWNLOAD_API}",
                        params={
                            "shareid":   share_id,
                            "uk":        uk,
                            "sign":      sign,
                            "timestamp": timestamp,
                            "fs_id":     fs_id,
                        },
                        headers=headers,
                    )
                    dl_resp.raise_for_status()
                    dl_data = dl_resp.json()
                    log.debug(f"[{domain}] download errno={dl_data.get('errno')}")

                    dl_errno = dl_data.get("errno", -1)
                    if dl_errno != 0:
                        last_error = {
                            -6: "Cookie expired or invalid. Update TERABOX_COOKIE in Railway.",
                            -9: "File not accessible with current session.",
                        }.get(dl_errno, f"Download API error {dl_errno}.")
                        continue

                    dlink = dl_data.get("dlink")
                    if not dlink:
                        last_error = "Empty download link returned."
                        continue

                    # Validate download URL
                    from utils.security import is_safe_url
                    ok, reason = is_safe_url(dlink)
                    if not ok:
                        last_error = f"Unsafe download URL: {reason}"
                        continue

                    log.info(f"TeraBox resolved via {domain}: {file_name} ({file_size} bytes)")
                    return FileMetadata(
                        file_name=file_name,
                        file_size=file_size,
                        download_url=dlink,
                        mime_type=self._mime_from_name(file_name),
                        provider="terabox",
                    )

                except httpx.HTTPStatusError as e:
                    last_error = f"HTTP {e.response.status_code} from {domain}"
                    continue
                except httpx.RequestError as e:
                    last_error = f"Network error on {domain}: {e}"
                    continue
                except Exception as e:
                    last_error = f"Error on {domain}: {e}"
                    continue

        # All domains failed
        cookie_hint = ""
        if not cookie:
            cookie_hint = (
                "\n\n⚠️ <b>TERABOX_COOKIE not set!</b>\n"
                "Add your TeraBox <code>ndus</code> cookie to Railway Variables.\n"
                "Get it from: terabox.com → F12 → Application → Cookies → ndus"
            )
        raise ProviderError(f"Could not download: {last_error}{cookie_hint}")

    async def stream_download(
        self, metadata: FileMetadata, dest_path: str
    ) -> AsyncGenerator[tuple[int, int], None]:
        downloaded = 0
        total = metadata.file_size
        cookie = _get_cookie()

        async with httpx.AsyncClient(
            headers=_build_headers("www.terabox.com", cookie),
            follow_redirects=True,
            timeout=config.DOWNLOAD_TIMEOUT,
        ) as client:
            try:
                async with client.stream("GET", metadata.download_url) as resp:
                    resp.raise_for_status()
                    cl = resp.headers.get("content-length")
                    if cl:
                        total = int(cl)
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
        try:
            async with httpx.AsyncClient(
                follow_redirects=True, timeout=10,
                headers={"User-Agent": _UA},
            ) as client:
                resp = await client.head(url)
                return str(resp.url)
        except Exception:
            return url

    @staticmethod
    def _extract_surl(url: str) -> str | None:
        # /s/CODE
        m = re.search(r"/s/([A-Za-z0-9_\-]+)", url)
        if m:
            return m.group(1)
        # ?surl=CODE or &surl=CODE
        m = re.search(r"[?&]surl=([A-Za-z0-9_\-]+)", url)
        if m:
            return m.group(1)
        return None

    @staticmethod
    def _mime_from_name(name: str) -> str:
        ext = Path(name).suffix.lower()
        return {
            ".mp4": "video/mp4", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
            ".mov": "video/quicktime", ".webm": "video/webm",
            ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
            ".webp": "image/webp", ".gif": "image/gif", ".pdf": "application/pdf",
            ".zip": "application/zip", ".rar": "application/x-rar-compressed",
            ".7z": "application/x-7z-compressed",
            ".doc": "application/msword",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xls": "application/vnd.ms-excel",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }.get(ext, "application/octet-stream")
