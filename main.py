#!/usr/bin/env python3
"""Receipt Automation Agent - CLI entry point."""
from __future__ import annotations

import asyncio
import sys

import typer
from rich.console import Console

from config import cfg

app = typer.Typer(help="Receipt Automation Agent")
console = Console()


@app.command()
def run():
    """Process the inbox once: fetch, parse, download receipts, upload to Zoho."""
    missing = cfg.validate()
    if missing:
        console.print(
            f"[red]Missing required config: {', '.join(missing)}[/red]"
        )
        console.print("Copy .env.example to .env and fill in the values.")
        sys.exit(1)

    # Ensure data directories exist
    cfg.receipt_dir.mkdir(parents=True, exist_ok=True)
    cfg.database_path.parent.mkdir(parents=True, exist_ok=True)

    from agent.orchestrator import Orchestrator

    orchestrator = Orchestrator()
    asyncio.run(orchestrator.run())


@app.command()
def setup():
    """Interactive setup: test connections and configure credentials."""
    console.print("[bold]Receipt Agent Setup[/bold]\n")

    missing = cfg.validate()
    if missing:
        console.print(f"[red]Missing config: {', '.join(missing)}[/red]")
        console.print("Copy .env.example to .env and fill in values first.\n")
        return

    # Test Gmail connection
    console.print("Testing Gmail connection...", end=" ")
    from email_poller.gmail import GmailPoller

    try:
        poller = GmailPoller()
        poller.connect()
        poller.disconnect()
        console.print("[green]OK[/green]")
    except Exception as e:
        console.print(f"[red]FAILED: {e}[/red]")

    # Test Anthropic API
    console.print("Testing Anthropic API...", end=" ")
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=cfg.anthropic_api_key)
        client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=10,
            messages=[{"role": "user", "content": "ping"}],
        )
        console.print("[green]OK[/green]")
    except Exception as e:
        console.print(f"[red]FAILED: {e}[/red]")

    # Test Zoho connection
    if cfg.zoho_client_id and cfg.zoho_refresh_token:
        console.print("Testing Zoho Books connection...", end=" ")
        try:
            from zoho.client import ZohoClient

            zoho = ZohoClient()
            asyncio.run(zoho.authenticate())
            console.print("[green]OK[/green]")
        except Exception as e:
            console.print(f"[red]FAILED: {e}[/red]")
    else:
        console.print("[yellow]Zoho Books not configured (optional for Phase 1)[/yellow]")

    console.print("\n[bold green]Setup complete.[/bold green]")


@app.command()
def list_vendors():
    """Show registered vendor downloaders."""
    from vendors.registry import VENDOR_REGISTRY

    console.print("[bold]Registered Vendors[/bold]\n")
    for key, cls in VENDOR_REGISTRY.items():
        console.print(f"  {key}: {cls.__name__}")

    if not VENDOR_REGISTRY:
        console.print("  (none registered yet)")


if __name__ == "__main__":
    app()
