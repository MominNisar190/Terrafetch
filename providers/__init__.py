"""
TerraFetch – Provider registry.
"""
from providers.terabox import TeraBoxProvider
from providers.terashare import TeraShareProvider
from providers.base import ProviderBase, ProviderError, FileMetadata

_PROVIDERS: list[ProviderBase] = [
    TeraBoxProvider(),
    TeraShareProvider(),
]


def get_provider(url: str) -> ProviderBase | None:
    """Return the first provider that can handle this URL, or None."""
    for p in _PROVIDERS:
        if p.can_handle(url):
            return p
    return None
