"""Trainline receipt downloader.

Trainline confirmation emails typically include a direct link to view/download
the booking confirmation or invoice. The email parser extracts this as
`receipt_url`. This downloader uses that URL when available, falling back to
navigating trainline.com to find the booking.
"""
from __future__ import annotations

from pathlib import Path

from playwright.async_api import BrowserContext, Page, TimeoutError as PwTimeout

from agent.email_parser import ParsedReceipt
from config import cfg
from vendors.registry import register_vendor


@register_vendor
class TrainlineDownloader:
    """Download Trainline booking receipts/invoices."""

    vendor_key = "trainline"

    async def download_receipt(
        self,
        browser: BrowserContext,
        credentials: dict,
        parsed: ParsedReceipt,
    ) -> Path:
        page = await browser.new_page()
        try:
            return await self._download(page, browser, credentials, parsed)
        finally:
            await page.close()

    async def _download(
        self,
        page: Page,
        browser: BrowserContext,
        credentials: dict,
        parsed: ParsedReceipt,
    ) -> Path:
        download_dir = cfg.receipt_dir
        download_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{parsed.expense_date}_{parsed.vendor_key}_{parsed.amount}.pdf"
        dest = download_dir / filename

        # Strategy 1: If the email parser found a direct receipt URL, use it
        if parsed.receipt_url:
            downloaded = await self._download_from_url(page, parsed.receipt_url, dest)
            if downloaded:
                return dest

        # Strategy 2: Log in to Trainline and find the booking
        await page.goto("https://www.thetrainline.com/my-account/trips", wait_until="networkidle")

        if "login" in page.url.lower() or "signin" in page.url.lower():
            await self._login(page, credentials)
            await page.goto("https://www.thetrainline.com/my-account/trips", wait_until="networkidle")

        # Find matching booking
        booking_link = await self._find_matching_booking(page, parsed)
        if booking_link:
            await booking_link.click()
            await page.wait_for_load_state("networkidle")

        # Look for receipt/invoice download
        receipt_link = await self._find_receipt_download(page)
        if receipt_link:
            async with page.expect_download(timeout=30000) as download_info:
                await receipt_link.click()
            download = await download_info.value
            await download.save_as(str(dest))
        else:
            # Fallback: print the booking page to PDF
            await page.emulate_media(media="print")
            await page.pdf(path=str(dest))

        return dest

    async def _download_from_url(self, page: Page, url: str, dest: Path) -> bool:
        """Try downloading a receipt directly from a URL found in the email."""
        try:
            response = await page.goto(url, wait_until="networkidle")
            if not response:
                return False

            content_type = response.headers.get("content-type", "")

            # If the URL directly serves a PDF
            if "application/pdf" in content_type:
                body = await response.body()
                dest.write_bytes(body)
                return True

            # If it's an HTML page, look for a download link or print to PDF
            download_link = await self._find_receipt_download(page)
            if download_link:
                async with page.expect_download(timeout=30000) as download_info:
                    await download_link.click()
                download = await download_info.value
                await download.save_as(str(dest))
                return True

            # Print the page as PDF (booking confirmation page)
            await page.emulate_media(media="print")
            await page.pdf(path=str(dest))
            return True
        except Exception:
            return False

    async def _login(self, page: Page, credentials: dict) -> None:
        """Handle Trainline login."""
        try:
            email_input = page.locator("input[type='email'], input[name='email']").first
            await email_input.wait_for(timeout=10000)
            await email_input.fill(credentials["username"])

            pw_input = page.locator("input[type='password'], input[name='password']").first
            await pw_input.fill(credentials["password"])

            submit_btn = page.locator("button[type='submit']").first
            await submit_btn.click()
            await page.wait_for_load_state("networkidle")
        except PwTimeout:
            # Wait for user to complete login manually
            await page.wait_for_url("**/my-account/**", timeout=120000)

    async def _find_matching_booking(self, page: Page, parsed: ParsedReceipt):
        """Find a booking card matching the parsed receipt."""
        booking_cards = await page.locator(
            "[data-testid='booking-card'], .booking-card, a[href*='booking'], a[href*='trip']"
        ).all()

        for card in booking_cards:
            text = await card.text_content()
            if not text:
                continue
            if parsed.order_id and parsed.order_id in text:
                return card
            if str(parsed.amount) in text:
                return card

        if booking_cards:
            return booking_cards[0]
        return None

    async def _find_receipt_download(self, page: Page):
        """Find a receipt/invoice download link."""
        selectors = [
            "a:has-text('Download invoice')",
            "a:has-text('Download receipt')",
            "a:has-text('Download PDF')",
            "a:has-text('Invoice')",
            "a:has-text('Receipt')",
            "button:has-text('Download invoice')",
            "button:has-text('Download receipt')",
            "a[href*='invoice']",
            "a[href*='receipt']",
            "a[href*='.pdf']",
        ]
        for sel in selectors:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    return el
            except (PwTimeout, Exception):
                continue
        return None
