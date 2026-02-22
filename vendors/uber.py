"""Uber receipt downloader via Playwright browser automation."""
from __future__ import annotations

import asyncio
from pathlib import Path

from playwright.async_api import BrowserContext, Page, TimeoutError as PwTimeout

from agent.email_parser import ParsedReceipt
from config import cfg
from vendors.registry import register_vendor


@register_vendor
class UberDownloader:
    """Download Uber trip receipts from riders.uber.com."""

    vendor_key = "uber"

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

        # Navigate to Uber's trip history
        await page.goto("https://riders.uber.com/trips", wait_until="networkidle")

        # Check if we need to log in (redirected to auth page)
        if "auth.uber.com" in page.url or "login" in page.url.lower():
            await self._login(page, credentials)
            # After login, navigate to trips
            await page.goto("https://riders.uber.com/trips", wait_until="networkidle")

        # Wait for the trip list to load
        await page.wait_for_selector("[data-testid='trip-card'], .trip-card, a[href*='/trips/']", timeout=15000)

        # Try to find the matching trip by date/amount
        trip_link = await self._find_matching_trip(page, parsed)
        if trip_link:
            await trip_link.click()
            await page.wait_for_load_state("networkidle")

        # Look for a "Download Invoice" or "Download Receipt" button/link
        receipt_link = await self._find_receipt_download(page)

        if receipt_link:
            async with page.expect_download(timeout=30000) as download_info:
                await receipt_link.click()
            download = await download_info.value
            await download.save_as(str(dest))
        else:
            # Fallback: print the page to PDF
            await page.emulate_media(media="print")
            await page.pdf(path=str(dest))

        return dest

    async def _login(self, page: Page, credentials: dict) -> None:
        """Handle Uber login flow."""
        # Enter email/phone
        email_input = page.locator("input[name='email'], input[id='useridInput'], input[type='email']").first
        await email_input.wait_for(timeout=10000)
        await email_input.fill(credentials["username"])

        # Click next/continue
        next_btn = page.locator("button[type='submit'], [data-testid='forward-button']").first
        await next_btn.click()
        await page.wait_for_load_state("networkidle")

        # Enter password if password field appears
        try:
            pw_input = page.locator("input[type='password'], input[name='password']").first
            await pw_input.wait_for(timeout=5000)
            await pw_input.fill(credentials["password"])

            submit_btn = page.locator("button[type='submit'], [data-testid='forward-button']").first
            await submit_btn.click()
            await page.wait_for_load_state("networkidle")
        except PwTimeout:
            pass  # Maybe SMS/OTP flow instead

        # Handle 2FA if it appears - wait for user to complete it
        try:
            # Check if we're on a verification page
            otp_input = page.locator("input[name='otp'], input[name='verificationCode'], input[autocomplete='one-time-code']").first
            await otp_input.wait_for(timeout=3000)

            # If we have a TOTP secret, generate the code
            if credentials.get("totp_secret"):
                import pyotp
                totp = pyotp.TOTP(credentials["totp_secret"])
                await otp_input.fill(totp.now())
                submit_btn = page.locator("button[type='submit']").first
                await submit_btn.click()
                await page.wait_for_load_state("networkidle")
            else:
                # Wait up to 2 minutes for user to manually complete 2FA
                await page.wait_for_url("**/riders.uber.com/**", timeout=120000)
        except PwTimeout:
            pass  # No 2FA prompt - already logged in

    async def _find_matching_trip(self, page: Page, parsed: ParsedReceipt):
        """Try to find a trip card matching the parsed receipt."""
        # Uber shows trips as cards/links - try to match by date or amount
        trip_cards = await page.locator(
            "[data-testid='trip-card'], .trip-card, a[href*='/trips/']"
        ).all()

        amount_str = str(parsed.amount)
        date_str = parsed.expense_date  # YYYY-MM-DD

        for card in trip_cards:
            text = await card.text_content()
            if not text:
                continue
            # Look for amount match in the card text
            if amount_str in text or parsed.order_id and parsed.order_id in text:
                return card

        # If no exact match, click the first trip (most recent)
        if trip_cards:
            return trip_cards[0]
        return None

    async def _find_receipt_download(self, page: Page):
        """Find a download receipt/invoice button on the trip detail page."""
        selectors = [
            "a:has-text('Download Invoice')",
            "a:has-text('Download Receipt')",
            "a:has-text('Download PDF')",
            "button:has-text('Download Invoice')",
            "button:has-text('Download Receipt')",
            "a[href*='invoice']",
            "a[href*='receipt']",
        ]
        for sel in selectors:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    return el
            except (PwTimeout, Exception):
                continue
        return None
