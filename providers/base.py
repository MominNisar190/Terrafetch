"""
TerraFetch – Base provider interface.
Every provider adapter must inherit ProviderBase and implement all methods.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import AsyncGenerator, Optional


@dataclass
class FileMetadata:
    file_name: str
    file_size: int        # bytes, 0 if unknown
    download_url: str
    mime_type: str = "application/octet-stream"
    provider: str = ""


class ProviderError(Exception):
    """Raised when a provider cannot resolve or download a file."""


class ProviderBase(ABC):
    """Abstract base class for file providers."""

    name: str = "base"
    allowed_domains: list[str] = []

    @abstractmethod
    def can_handle(self, url: str) -> bool:
        """Return True if this provider can handle the given URL."""

    @abstractmethod
    async def get_metadata(self, url: str) -> FileMetadata:
        """
        Resolve the shared link and return file metadata.
        Raises ProviderError on failure.
        """

    @abstractmethod
    async def stream_download(
        self, metadata: FileMetadata, dest_path: str
    ) -> AsyncGenerator[tuple[int, int], None]:
        """
        Stream-download the file to dest_path.
        Yields (bytes_downloaded, total_bytes) tuples for progress reporting.
        Raises ProviderError on failure.
        """

    def validate_url(self, url: str) -> None:
        """Raise ProviderError if the URL is not a valid share link for this provider."""
        from utils.security import is_safe_url
        ok, reason = is_safe_url(url)
        if not ok:
            raise ProviderError(f"URL failed safety check: {reason}")
