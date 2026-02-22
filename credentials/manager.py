"""Credential manager using system keyring with terminal prompts."""
from __future__ import annotations

import json

import keyring
from rich.console import Console
from rich.prompt import Prompt

SERVICE_NAME = "receipt-agent"
console = Console()


def _keyring_key(vendor_key: str) -> str:
    return f"vendor:{vendor_key}"


def get_credentials(vendor_key: str) -> dict | None:
    """Retrieve stored credentials for a vendor. Returns None if not found."""
    raw = keyring.get_password(SERVICE_NAME, _keyring_key(vendor_key))
    if raw is None:
        return None
    return json.loads(raw)


def store_credentials(vendor_key: str, creds: dict) -> None:
    """Store credentials for a vendor in the system keyring."""
    keyring.set_password(SERVICE_NAME, _keyring_key(vendor_key), json.dumps(creds))


def delete_credentials(vendor_key: str) -> None:
    """Remove stored credentials for a vendor."""
    try:
        keyring.delete_password(SERVICE_NAME, _keyring_key(vendor_key))
    except keyring.errors.PasswordDeleteError:
        pass


def prompt_for_credentials(vendor_key: str, vendor_name: str) -> dict:
    """Prompt the user in the terminal for credentials, then store them."""
    console.print(
        f"\n[bold yellow]New vendor detected: {vendor_name}[/bold yellow]"
    )
    console.print(
        f"Please provide login credentials for [bold]{vendor_name}[/bold] "
        f"to download receipts.\n"
    )

    username = Prompt.ask("  Email / Username")
    password = Prompt.ask("  Password", password=True)

    totp_secret = Prompt.ask(
        "  TOTP secret (leave blank if no 2FA)", default=""
    )

    creds = {"username": username, "password": password}
    if totp_secret:
        creds["totp_secret"] = totp_secret

    store_credentials(vendor_key, creds)
    console.print(f"[green]Credentials stored securely for {vendor_name}.[/green]\n")
    return creds


def get_or_prompt(vendor_key: str, vendor_name: str) -> dict:
    """Get credentials from keyring, or prompt the user if not found."""
    creds = get_credentials(vendor_key)
    if creds is None:
        creds = prompt_for_credentials(vendor_key, vendor_name)
    return creds
