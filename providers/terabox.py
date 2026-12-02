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

        # Fallback: yt-dlp
        result = await self._try_ytdlp(url)
        if result:
            return result

        cookie_hint = ""
        if not cookie:
            cookie_hint = (
                "\n\n⚠️ <b>Tip:</b> Add <code>TERABOX_COOKIE</code> (your TeraBox <code>ndus</code> "
                "cookie value) to Railway Variables for better reliability."
            )
        raise ProviderError(
            f"Could not resolve this TeraBox link. "
            f"The link may be expired, private, or regionally restricted.{cookie_hint}"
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
        """Use yt-dlp to extract direct URL — no cookie needed for public links."""
        try:
            import yt_dlp  # type: ignore
            import asyncio

            loop = asyncio.get_event_loop()

            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,  # Only extract info
                "format": "best",
            }

            def _extract():
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    return ydl.extract_info(url, download=False)

            info = await asyncio.wait_for(
                loop.run_in_executor(None, _extract),
                timeout=30,
            )
            if not info:
                return None

            # Get direct URL from formats
            formats = info.get("formats", [])
            direct_url = None
            if formats:
                # Pick best format with direct URL
                for fmt in reversed(formats):
                    u = fmt.get("url", "")
                    if u and u.startswith("http"):
                        direct_url = u
                        break
            if not direct_url:
                direct_url = info.get("url", "")

            if not direct_url:
                return None

            file_name  = sanitise_filename(info.get("title") or info.get("filename") or "download")
            if not Path(file_name).suffix:
                file_name += ".mp4"
            file_size  = info.get("filesize") or info.get("filesize_approx") or 0

            log.info(f"TeraBox resolved via yt-dlp: {file_name}")
            return FileMetadata(
                file_name=file_name,
                file_size=int(file_size),
                download_url=direct_url,
                mime_type=_mime(file_name),
                provider="terabox",
            )
        except Exception as e:
            log.debug(f"yt-dlp TeraBox extraction failed: {e}")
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
