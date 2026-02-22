"""Cursor (cursor.com) billing receipt downloader.

Cursor uses Stripe for subscription billing. Invoices can be found under
cursor.com → Settings → Billing, or via Stripe-hosted invoice links
included in billing emails.
"""
from __future__ import annotations

from pathlib import Path

from playwright.async_api import BrowserContext, Page, TimeoutError as PwTimeout

from agent.email_parser import ParsedReceipt
from config import cfg
from vendors.registry import register_vendor


@register_vendor
class CursorDownloader:
    """Download Cursor billing invoices."""

    vendor_key = "cursor"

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

        # Strategy 1: If the email has a direct Stripe invoice URL
        if parsed.receipt_url:
            downloaded = await self._download_stripe_receipt(page, parsed.receipt_url, dest)
            if downloaded:
                return dest

        # Strategy 2: Log in to Cursor settings and find the invoice
        await page.goto("https://www.cursor.com/settings", wait_until="networkidle")

        if "login" in page.url.lower() or "sign" in page.url.lower():
            await self._login(page, credentials)
            await page.goto("https://www.cursor.com/settings", wait_until="networkidle")

        # Navigate to billing / manage subscription
        await self._navigate_to_billing(page)

        # Find and download the matching invoice (usually Stripe portal)
        invoice_link = await self._find_matching_invoice(page, parsed)
        if invoice_link:
            async with page.expect_download(timeout=30000) as download_info:
                await invoice_link.click()
            download = await download_info.value
            await download.save_as(str(dest))
        else:
            await page.emulate_media(media="print")
            await page.pdf(path=str(dest))

        return dest

    async def _download_stripe_receipt(self, page: Page, url: str, dest: Path) -> bool:
        """Download receipt from a Stripe-hosted invoice URL."""
        try:
            await page.goto(url, wait_until="networkidle")

            download_btn = None
            for sel in [
                "a:has-text('Download invoice')",
                "a:has-text('Download PDF')",
                "a:has-text('Download receipt')",
                "a[href*='pdf']",
                "button:has-text('Download')",
            ]:
                try:
                    el = page.locator(sel).first
                    if await el.is_visible(timeout=2000):
                        download_btn = el
                        break
                except (PwTimeout, Exception):
                    continue

            if download_btn:
                async with page.expect_download(timeout=30000) as download_info:
                    await download_btn.click()
                download = await download_info.value
                await download.save_as(str(dest))
                return True

            # Print Stripe page as PDF fallback
            await page.emulate_media(media="print")
            await page.pdf(path=str(dest))
            return True
        except Exception:
            return False

    async def _login(self, page: Page, credentials: dict) -> None:
        """Handle Cursor login (GitHub OAuth or email)."""
        try:
            email_input = page.locator("input[type='email'], input[name='email']").first
            await email_input.wait_for(timeout=10000)
            await email_input.fill(credentials["username"])

            pw_input = page.locator("input[type='password'], input[name='password']").first
            await pw_input.wait_for(timeout=5000)
            await pw_input.fill(credentials["password"])

            submit_btn = page.locator("button[type='submit']").first
            await submit_btn.click()
            await page.wait_for_load_state("networkidle")
        except PwTimeout:
            # May require GitHub OAuth - wait for user to complete manually
            await page.wait_for_url("**/cursor.com/**", timeout=120000)

    async def _navigate_to_billing(self, page: Page) -> None:
        """Navigate to billing section which opens Stripe portal."""
        for sel in [
            "a:has-text('Manage Subscription')",
            "a:has-text('Billing')",
            "button:has-text('Manage Subscription')",
            "button:has-text('Billing')",
            "a[href*='billing']",
            "a[href*='stripe']",
        ]:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    await el.click()
                    await page.wait_for_load_state("networkidle")
                    break
            except (PwTimeout, Exception):
                continue

        # Stripe portal often opens - look for invoices there
        for sel in [
            "a:has-text('Invoice history')",
            "a:has-text('Invoices')",
            "button:has-text('Invoice history')",
            "[data-testid*='invoice']",
        ]:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=3000):
                    await el.click()
                    await page.wait_for_load_state("networkidle")
                    return
            except (PwTimeout, Exception):
                continue

    async def _find_matching_invoice(self, page: Page, parsed: ParsedReceipt):
        """Find a download link for the matching invoice in Stripe portal."""
        invoice_rows = await page.locator(
            "tr, [data-testid*='invoice'], .InvoiceRow"
        ).all()

        amount_str = str(parsed.amount)

        for row in invoice_rows:
            text = await row.text_content()
            if not text:
                continue
            if amount_str in text or parsed.expense_date in text:
                for sel in [
                    "a:has-text('PDF')",
                    "a:has-text('Download')",
                    "a[href*='pdf']",
                    "a[href*='invoice']",
                ]:
                    try:
                        link = row.locator(sel).first
                        if await link.is_visible(timeout=1000):
                            return link
                    except (PwTimeout, Exception):
                        continue

        for sel in [
            "a:has-text('Download')",
            "a:has-text('PDF')",
            "a[href*='pdf']",
        ]:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    return el
            except (PwTimeout, Exception):
                continue

        return None
