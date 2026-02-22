"""Base protocol for vendor receipt downloaders."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from playwright.async_api import BrowserContext

from agent.email_parser import ParsedReceipt


class VendorDownloader(Protocol):
    """Interface that all vendor-specific downloaders must implement."""

    vendor_key: str

    async def download_receipt(
        self,
        browser: BrowserContext,
        credentials: dict,
        parsed: ParsedReceipt,
    ) -> Path:
        """Download the receipt and return the local file path."""
        ...
