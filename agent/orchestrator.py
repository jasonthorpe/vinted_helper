"""Main orchestrator that ties all components together."""
from __future__ import annotations

import logging
from pathlib import Path

import httpx
from rich.console import Console

from agent.email_parser import EmailParser, ParsedReceipt
from config import cfg
from credentials.manager import get_or_prompt
from db.models import Database
from email_poller.base import FetchedEmail
from email_poller.gmail import GmailPoller
from vendors.generic import download_with_browser_agent
from vendors.registry import get_downloader
from zoho.client import ZohoClient
from zoho.expense_matcher import ExpenseMatcher

logger = logging.getLogger(__name__)

console = Console()


class Orchestrator:
    def __init__(self):
        self.db = Database()
        self.db.init_schema()
        self.poller = GmailPoller()
        self.parser = EmailParser()
        self.zoho: ZohoClient | None = None
        self.matcher: ExpenseMatcher | None = None

    async def _init_zoho(self) -> bool:
        """Initialize Zoho client if configured. Returns True if available."""
        if not cfg.zoho_client_id or not cfg.zoho_refresh_token:
            console.print(
                "[yellow]Zoho Books not configured - skipping expense upload.[/yellow]"
            )
            return False
        self.zoho = ZohoClient()
        await self.zoho.authenticate()
        self.matcher = ExpenseMatcher(self.zoho)
        return True

    async def run(self, once: bool = True) -> None:
        """Process the inbox."""
        zoho_available = await self._init_zoho()

        console.print("[bold]Connecting to Gmail...[/bold]")
        self.poller.connect()

        try:
            await self._process_inbox(zoho_available)
        finally:
            self.poller.disconnect()
            if self.zoho:
                await self.zoho.close()

    async def _process_inbox(self, zoho_available: bool) -> None:
        console.print("Fetching unread emails...")
        emails = self.poller.fetch_unread()

        if not emails:
            console.print("[dim]No unread emails found.[/dim]")
            return

        console.print(f"Found [bold]{len(emails)}[/bold] unread email(s).\n")

        for email in emails:
            await self._process_email(email, zoho_available)

    async def _process_email(
        self, email: FetchedEmail, zoho_available: bool
    ) -> None:
        # Skip if already processed
        if self.db.is_email_processed(email.message_id):
            console.print(f"[dim]Skipping already processed: {email.subject}[/dim]")
            return

        console.print(f"[bold]Processing:[/bold] {email.subject}")
        console.print(f"  From: {email.sender}")

        # Parse with Claude
        try:
            parsed = self.parser.parse(email)
        except Exception as e:
            console.print(f"  [red]Parse error: {e}[/red]")
            self.db.insert_email(
                message_id=email.message_id,
                status="error",
            )
            return

        if parsed.confidence < 0.3:
            console.print(
                f"  [yellow]Low confidence ({parsed.confidence:.0%}) - "
                f"skipping (not a receipt?)[/yellow]"
            )
            self.db.insert_email(
                message_id=email.message_id,
                vendor=parsed.vendor,
                vendor_key=parsed.vendor_key,
                status="skipped_low_confidence",
            )
            return

        console.print(
            f"  Vendor: {parsed.vendor} | "
            f"Amount: {parsed.amount} {parsed.currency} | "
            f"Date: {parsed.expense_date} | "
            f"Confidence: {parsed.confidence:.0%}"
        )
        if parsed.order_id:
            console.print(f"  Order ID: {parsed.order_id}")

        # Insert into DB
        email_id = self.db.insert_email(
            message_id=email.message_id,
            vendor=parsed.vendor,
            vendor_key=parsed.vendor_key,
            amount=str(parsed.amount),
            currency=parsed.currency,
            expense_date=parsed.expense_date,
            description=parsed.description,
            order_id=parsed.order_id,
            status="parsed",
        )

        # Get receipt file
        receipt_path = await self._get_receipt(email, parsed, email_id)

        # Upload to Zoho if available
        if zoho_available and receipt_path and self.matcher:
            try:
                expense_id = await self.matcher.find_or_create_expense(parsed)
                await self.matcher.attach_and_annotate(
                    expense_id, receipt_path, parsed
                )
                self.db.update_email_status(
                    email_id,
                    status="completed",
                    receipt_path=str(receipt_path),
                    zoho_expense_id=expense_id,
                )
                console.print("  [green]Done - receipt uploaded to Zoho.[/green]\n")
            except Exception as e:
                console.print(f"  [red]Zoho error: {e}[/red]")
                self.db.update_email_status(
                    email_id,
                    status="zoho_error",
                    receipt_path=str(receipt_path) if receipt_path else None,
                    error_message=str(e),
                )
        elif receipt_path:
            self.db.update_email_status(
                email_id,
                status="receipt_downloaded",
                receipt_path=str(receipt_path),
            )
            console.print(f"  [green]Receipt saved: {receipt_path}[/green]\n")
        else:
            self.db.update_email_status(email_id, status="no_receipt")
            console.print("  [yellow]No receipt obtained.[/yellow]\n")

        # Mark email as read
        self.poller.mark_as_read(email.message_id)

    async def _get_receipt(
        self,
        email: FetchedEmail,
        parsed: ParsedReceipt,
        email_id: int,
    ) -> Path | None:
        """Try to get a receipt file, in priority order:

        1. PDF attachment
        2. Image attachment
        3. Direct receipt URL from email (httpx download)
        4. Vendor-specific Playwright downloader
        5. Generic AI browser agent (browser-use) as last resort
        """
        cfg.receipt_dir.mkdir(parents=True, exist_ok=True)
        base_name = f"{parsed.expense_date}_{parsed.vendor_key}_{parsed.amount}"

        # 1. Check for PDF attachment
        for att in email.attachments:
            if att.content_type == "application/pdf" or att.filename.lower().endswith(
                ".pdf"
            ):
                path = cfg.receipt_dir / f"{base_name}.pdf"
                path.write_bytes(att.data)
                console.print(f"  Saved PDF attachment: {path.name}")
                self.db.log_download(
                    email_id, parsed.vendor_key, str(path), len(att.data)
                )
                return path

        # 2. Check for image attachments (receipt images)
        for att in email.attachments:
            if att.content_type.startswith("image/"):
                ext = att.content_type.split("/")[-1]
                path = cfg.receipt_dir / f"{base_name}.{ext}"
                path.write_bytes(att.data)
                console.print(f"  Saved image attachment: {path.name}")
                self.db.log_download(
                    email_id, parsed.vendor_key, str(path), len(att.data)
                )
                return path

        # 3. Try direct URL download (receipt link found in email body)
        if parsed.receipt_url:
            console.print(f"  Downloading receipt from URL: {parsed.receipt_url}")
            path = await self._download_from_url(parsed.receipt_url, base_name)
            if path:
                self.db.log_download(
                    email_id, parsed.vendor_key, str(path), path.stat().st_size
                )
                return path

        # 4. Try vendor-specific downloader (Playwright)
        downloader_cls = get_downloader(parsed.vendor_key)
        if downloader_cls:
            console.print(
                f"  Using {downloader_cls.__name__} to download receipt..."
            )
            try:
                creds = get_or_prompt(parsed.vendor_key, parsed.vendor)
                receipt_path = await self._run_vendor_download(
                    downloader_cls, creds, parsed
                )
                if receipt_path:
                    self.db.log_download(
                        email_id,
                        parsed.vendor_key,
                        str(receipt_path),
                        receipt_path.stat().st_size,
                    )
                    return receipt_path
            except Exception as e:
                console.print(f"  [red]Download failed: {e}[/red]")

        # 5. Generic AI browser agent as last resort
        console.print(
            f"  [cyan]Trying AI browser agent for '{parsed.vendor}'...[/cyan]"
        )
        try:
            creds = get_or_prompt(parsed.vendor_key, parsed.vendor)
            receipt_path = await download_with_browser_agent(parsed, creds)
            if receipt_path:
                console.print(f"  AI agent downloaded: {receipt_path.name}")
                self.db.log_download(
                    email_id,
                    parsed.vendor_key,
                    str(receipt_path),
                    receipt_path.stat().st_size,
                )
                return receipt_path
        except Exception as e:
            console.print(f"  [red]AI browser agent failed: {e}[/red]")

        return None

    async def _download_from_url(
        self, url: str, base_name: str
    ) -> Path | None:
        """Download a receipt directly from a URL found in the email."""
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()

                content_type = resp.headers.get("content-type", "")

                if "application/pdf" in content_type:
                    ext = "pdf"
                elif "image/png" in content_type:
                    ext = "png"
                elif "image/jpeg" in content_type:
                    ext = "jpeg"
                else:
                    # Not a direct file download - skip (vendor downloader will handle)
                    console.print("  [dim]URL is not a direct file download, skipping.[/dim]")
                    return None

                path = cfg.receipt_dir / f"{base_name}.{ext}"
                path.write_bytes(resp.content)
                console.print(f"  Downloaded from URL: {path.name}")
                return path

        except Exception as e:
            console.print(f"  [yellow]URL download failed: {e}[/yellow]")
            return None

    async def _run_vendor_download(
        self,
        downloader_cls: type,
        creds: dict,
        parsed: ParsedReceipt,
    ) -> Path | None:
        """Run a vendor downloader with a Playwright browser context."""
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            # Use persistent context to retain cookies between runs
            profile_dir = Path.home() / ".receipt_agent" / "browser_profiles" / parsed.vendor_key
            profile_dir.mkdir(parents=True, exist_ok=True)

            browser = await pw.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=False,  # Visible so user can intervene if needed
            )
            try:
                downloader = downloader_cls()
                return await downloader.download_receipt(browser, creds, parsed)
            finally:
                await browser.close()
