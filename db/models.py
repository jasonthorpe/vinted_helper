"""SQLite database schema and query helpers."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from config import cfg

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT UNIQUE NOT NULL,
    vendor TEXT,
    vendor_key TEXT,
    amount TEXT,
    currency TEXT,
    expense_date TEXT,
    description TEXT,
    order_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    error_message TEXT,
    receipt_path TEXT,
    zoho_expense_id TEXT,
    created_at TEXT NOT NULL,
    processed_at TEXT
);

CREATE TABLE IF NOT EXISTS vendor_configs (
    vendor_key TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    downloader_type TEXT NOT NULL DEFAULT 'specific',
    notes TEXT
);

CREATE TABLE IF NOT EXISTS download_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_id INTEGER REFERENCES processed_emails(id),
    vendor_key TEXT NOT NULL,
    receipt_path TEXT NOT NULL,
    file_size_bytes INTEGER,
    zoho_expense_id TEXT,
    created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or cfg.database_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def init_schema(self):
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    # -- Processed emails --

    def is_email_processed(self, message_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM processed_emails WHERE message_id = ?", (message_id,)
        ).fetchone()
        return row is not None

    def insert_email(
        self,
        message_id: str,
        vendor: str | None = None,
        vendor_key: str | None = None,
        amount: str | None = None,
        currency: str | None = None,
        expense_date: str | None = None,
        description: str | None = None,
        order_id: str | None = None,
        status: str = "pending",
    ) -> int:
        now = datetime.utcnow().isoformat()
        cursor = self.conn.execute(
            """INSERT INTO processed_emails
               (message_id, vendor, vendor_key, amount, currency,
                expense_date, description, order_id, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                message_id,
                vendor,
                vendor_key,
                amount,
                currency,
                expense_date,
                description,
                order_id,
                status,
                now,
            ),
        )
        self.conn.commit()
        return cursor.lastrowid

    def update_email_status(
        self,
        email_id: int,
        status: str,
        receipt_path: str | None = None,
        zoho_expense_id: str | None = None,
        error_message: str | None = None,
    ):
        now = datetime.utcnow().isoformat()
        self.conn.execute(
            """UPDATE processed_emails
               SET status = ?, receipt_path = ?, zoho_expense_id = ?,
                   error_message = ?, processed_at = ?
               WHERE id = ?""",
            (status, receipt_path, zoho_expense_id, error_message, now, email_id),
        )
        self.conn.commit()

    def get_pending_emails(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM processed_emails WHERE status = 'pending' ORDER BY created_at"
        ).fetchall()

    # -- Download log --

    def log_download(
        self,
        email_id: int,
        vendor_key: str,
        receipt_path: str,
        file_size_bytes: int | None = None,
        zoho_expense_id: str | None = None,
    ):
        now = datetime.utcnow().isoformat()
        self.conn.execute(
            """INSERT INTO download_log
               (email_id, vendor_key, receipt_path, file_size_bytes,
                zoho_expense_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (email_id, vendor_key, receipt_path, file_size_bytes, zoho_expense_id, now),
        )
        self.conn.commit()
