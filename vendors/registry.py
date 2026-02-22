"""Vendor downloader registry. Maps vendor_key -> downloader class."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vendors.base import VendorDownloader

# Vendor-specific downloaders are registered here as they're implemented.
# Format: "vendor_key" -> DownloaderClass
VENDOR_REGISTRY: dict[str, type[VendorDownloader]] = {}


def register_vendor(cls: type[VendorDownloader]) -> type[VendorDownloader]:
    """Decorator to register a vendor downloader."""
    VENDOR_REGISTRY[cls.vendor_key] = cls
    return cls


def get_downloader(vendor_key: str) -> type[VendorDownloader] | None:
    """Look up a registered downloader by vendor key."""
    return VENDOR_REGISTRY.get(vendor_key)
