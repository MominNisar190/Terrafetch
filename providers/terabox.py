"""
TerraFetch – TeraBox provider adapter.

Strategy (tries in order):
1. Use TERABOX_COOKIE from env if set → full API access
2. Use yt-dlp TeraBox extractor (cookieless fallback)
3. Try public API domains with auto-fetched jsToken

Only public, non-password-protected links are supported.
"""
from __future__ import annotations

import os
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

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

_API_HOSTS = [
    "www.terabox.app",
    "www.1024tera.com",
    "www.terabox.com",
    "www.teraboxapp.com",
]


def _headers(host: str, cookie: str = "") -> dict:
    h = {
        "User-Agent": _UA,
        "Accept": "application/json, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"https://{host}/",
    }
    if cookie:
        h["Cookie"] = cookie if cookie.startswith("ndus=") else f"ndus={cookie}"
    return h


class TeraBoxProvider(ProviderBase):
    name = "terabox"
    allowed_domains = TERABOX_DOMAINS

    def can_handle(self, url: str) -> bool:
        from utils.validators import detect_provider
        return detect_provider(url) == "terabox"

    async def get_metadata(self, url: str) -> FileMetadata:
        self.validate_url(url)

        # Resolve redirect (terasharefile.com → terabox.app)
        url = await _resolve_redirect(url)
        log.debug(f"Resolved URL: {url}")

        surl = _extract_surl(url)
        if not surl:
            raise ProviderError(
                "Could not extract share code from TeraBox URL.\n"
                "Please use a direct /s/ share link."
            )

        cookie = os.getenv("TERABOX_COOKIE", "").strip()

        # Try API method first
        result = await self._try_api(surl, url, cookie)
        if result:
            return result

        # yt-dlp fallback disabled (TeraBox /sharing/link URLs are unsupported by yt-dlp)

        cookie_hint = ""
        if not cookie:
            cookie_hint = (
                "\n\n⚙️ <b>To fix: add TERABOX_COOKIE to Railway Variables</b>\n"
                "1. Login to terabox.com in your browser\n"
                "2. F12 → Application → Cookies → www.terabox.com\n"
                "3. Find <code>ndus</code> → copy its value\n"
                "4. Railway → Variables → <code>TERABOX_COOKIE</code> = that value\n"
                "5. Redeploy"
            )
        raise ProviderError(
            f"Could not download this TeraBox file.\n"
            f"The link may be expired, private, or geo-blocked from this server.{cookie_hint}"
        )

    async def _try_api(self, surl: str, original_url: str, cookie: str) -> FileMetadata | None:
        """Try TeraBox API across multiple hosts."""
        async with httpx.AsyncClient(follow_redirects=True, timeout=20) as client:
            for host in _API_HOSTS:
                try:
                    h = _headers(host, cookie)

                    # Get share info
                    r = await client.get(
                        f"https://{host}/api/shorturlinfo",
                        params={"shorturl": surl, "root": "1"},
                        headers=h,
                    )
                    r.raise_for_status()
                    info = r.json()
                    errno = info.get("errno", -1)
                    log.debug(f"[{host}] shorturlinfo errno={errno}")

                    if errno != 0:
                        continue

                    file_list = info.get("list", [])
                    if not file_list:
                        continue

                    fi        = file_list[0]
                    file_name = sanitise_filename(fi.get("server_filename", "download"))
                    file_size = int(fi.get("size", 0))
                    fs_id     = fi.get("fs_id")
                    share_id  = info.get("shareid")
                    uk        = info.get("uk")
                    sign      = info.get("sign")
                    timestamp = info.get("timestamp")

                    if not all([fs_id, share_id, uk, sign, timestamp]):
                        continue

                    # Get download link
                    dr = await client.get(
                        f"https://{host}/api/download",
                        params={
                            "shareid": share_id, "uk": uk,
                            "sign": sign, "timestamp": timestamp,
                            "fs_id": fs_id,
                        },
                        headers=h,
                    )
                    dr.raise_for_status()
                    dl_data = dr.json()
                    dl_errno = dl_data.get("errno", -1)
                    log.debug(f"[{host}] download errno={dl_errno}")

                    if dl_errno != 0:
                        continue

                    dlink = dl_data.get("dlink")
                    if not dlink:
                        continue

                    log.info(f"TeraBox resolved via API [{host}]: {file_name}")
                    return FileMetadata(
                        file_name=file_name,
                        file_size=file_size,
                        download_url=dlink,
                        mime_type=_mime(file_name),
                        provider="terabox",
                    )

                except Exception as e:
                    log.debug(f"[{host}] API error: {e}")
                    continue
        return None

    async def _try_ytdlp(self, url: str) -> FileMetadata | None:
        """
        yt-dlp does NOT reliably support TeraBox /sharing/link URLs.
        This fallback is intentionally disabled — it always fails with
        'Unsupported URL' for TeraBox share links and wastes 10+ seconds.
        """
        log.debug("yt-dlp TeraBox fallback disabled (unsupported URL format)")
        return None

    async def stream_download(
        self, metadata: FileMetadata, dest_path: str
    ) -> AsyncGenerator[tuple[int, int], None]:
        downloaded = 0
        total = metadata.file_size
        cookie = os.getenv("TERABOX_COOKIE", "").strip()

        async with httpx.AsyncClient(
            headers=_headers("www.terabox.com", cookie),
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
                raise ProviderError("Download timed out. Try again.")
            except Exception as e:
                raise ProviderError(f"Download error: {e}")


# ── Helpers ───────────────────────────────────────────────────────────────────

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


def _extract_surl(url: str) -> str | None:
    m = re.search(r"/s/([A-Za-z0-9_\-]+)", url)
    if m:
        return m.group(1)
    m = re.search(r"[?&]surl=([A-Za-z0-9_\-]+)", url)
    if m:
        return m.group(1)
    return None


def _mime(name: str) -> str:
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
    }.get(ext, "application/octet-stream")
