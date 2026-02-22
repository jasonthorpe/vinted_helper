from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


class Config:
    # Gmail
    gmail_address: str = os.getenv("GMAIL_ADDRESS", "")
    gmail_app_password: str = os.getenv("GMAIL_APP_PASSWORD", "")

    # Anthropic
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")

    # Zoho Books
    zoho_client_id: str = os.getenv("ZOHO_CLIENT_ID", "")
    zoho_client_secret: str = os.getenv("ZOHO_CLIENT_SECRET", "")
    zoho_refresh_token: str = os.getenv("ZOHO_REFRESH_TOKEN", "")
    zoho_organization_id: str = os.getenv("ZOHO_ORGANIZATION_ID", "")

    # Agent
    poll_interval: int = int(os.getenv("POLL_INTERVAL_SECONDS", "60"))
    receipt_dir: Path = Path(os.getenv("RECEIPT_DOWNLOAD_DIR", "./data/receipts"))
    database_path: Path = Path(os.getenv("DATABASE_PATH", "./data/receipt_agent.db"))

    @classmethod
    def validate(cls) -> list[str]:
        """Return list of missing required config values."""
        missing = []
        if not cls.gmail_address:
            missing.append("GMAIL_ADDRESS")
        if not cls.gmail_app_password:
            missing.append("GMAIL_APP_PASSWORD")
        if not cls.anthropic_api_key:
            missing.append("ANTHROPIC_API_KEY")
        return missing


cfg = Config()
