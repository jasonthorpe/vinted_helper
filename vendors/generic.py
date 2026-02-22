"""Generic receipt downloader using browser-use (AI browser agent).

This module provides a fallback for vendors without a dedicated downloader.
It uses the browser-use library with Claude to autonomously navigate vendor
websites and download receipts.
"""
from __future__ import annotations

import logging
from pathlib import Path

from config import cfg
from agent.email_parser import ParsedReceipt

logger = logging.getLogger(__name__)


async def download_with_browser_agent(
    parsed: ParsedReceipt,
    credentials: dict | None = None,
) -> Path | None:
    """Use an AI browser agent to find and download a receipt.

    This is the fallback for vendors without a dedicated Playwright downloader.
    It gives Claude control of a browser via browser-use to autonomously navigate
    the vendor's website and locate the receipt.

    Returns the path to the downloaded file, or None if it couldn't be obtained.
    """
    try:
        from browser_use import Agent, Browser, BrowserConfig
        from langchain_anthropic import ChatAnthropic
    except ImportError:
        logger.warning(
            "browser-use or langchain-anthropic not installed. "
            "Install with: pip install browser-use langchain-anthropic"
        )
        return None

    download_dir = cfg.receipt_dir
    download_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{parsed.expense_date}_{parsed.vendor_key}_{parsed.amount}.pdf"
    dest = download_dir / filename

    # Build the task description for the AI agent
    task = _build_task(parsed, credentials, str(download_dir))

    llm = ChatAnthropic(
        model="claude-sonnet-4-6",
        api_key=cfg.anthropic_api_key,
    )

    browser = Browser(
        config=BrowserConfig(
            headless=False,  # Visible so user can intervene if needed
        ),
    )

    try:
        agent = Agent(
            task=task,
            llm=llm,
            browser=browser,
            max_actions_per_step=5,
        )
        result = await agent.run(max_steps=30)

        # Check if a file was downloaded to our receipt directory
        if dest.exists():
            return dest

        # Look for any recently downloaded file matching the vendor
        for f in sorted(download_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if f.is_file() and f.suffix in (".pdf", ".png", ".jpg", ".jpeg"):
                if parsed.vendor_key in f.name.lower() or f.stat().st_mtime > _recent_threshold():
                    # Rename to our standard naming convention
                    f.rename(dest)
                    return dest

        logger.warning("Browser agent completed but no receipt file was found.")
        return None

    except Exception as e:
        logger.error(f"Browser agent failed for {parsed.vendor}: {e}")
        return None
    finally:
        await browser.close()


def _build_task(parsed: ParsedReceipt, credentials: dict | None, download_dir: str) -> str:
    """Build a natural language task description for the browser agent."""
    parts = [
        f"Download a receipt/invoice from {parsed.vendor}.",
        f"The expense is for {parsed.amount} {parsed.currency} on {parsed.expense_date}.",
    ]

    if parsed.description:
        parts.append(f"Description: {parsed.description}")
    if parsed.order_id:
        parts.append(f"Order/reference number: {parsed.order_id}")
    if parsed.receipt_url:
        parts.append(f"Start by visiting this URL: {parsed.receipt_url}")

    if credentials:
        parts.append(f"Login email: {credentials.get('username', 'N/A')}")
        parts.append(f"Login password: {credentials.get('password', 'N/A')}")

    parts.extend([
        "",
        "Steps:",
        f"1. Navigate to {parsed.vendor}'s website.",
        "2. Log in if necessary using the credentials provided.",
        "3. Find the invoice/receipt matching the amount, date, or order number above.",
        "4. Download the receipt as a PDF. If no PDF download is available, "
        "look for a 'Print' option or a receipt page you can save.",
        f"5. Save the downloaded file to: {download_dir}",
        "",
        "If you encounter 2FA or CAPTCHA, wait for the user to complete it.",
        "If you cannot find the specific receipt, download the most recent one.",
    ])

    return "\n".join(parts)


def _recent_threshold() -> float:
    """Return a timestamp from 5 minutes ago."""
    import time
    return time.time() - 300
