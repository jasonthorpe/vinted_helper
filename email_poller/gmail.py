"""Gmail IMAP poller implementation."""
from __future__ import annotations

import email
import email.policy
import imaplib
from email.message import EmailMessage

from config import cfg
from email_poller.base import EmailAttachment, FetchedEmail

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993


class GmailPoller:
    def __init__(self):
        self._imap: imaplib.IMAP4_SSL | None = None

    def connect(self) -> None:
        self._imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
        self._imap.login(cfg.gmail_address, cfg.gmail_app_password)
        self._imap.select("INBOX")

    def disconnect(self) -> None:
        if self._imap:
            try:
                self._imap.close()
                self._imap.logout()
            except Exception:
                pass
            self._imap = None

    def fetch_unread(self) -> list[FetchedEmail]:
        if not self._imap:
            raise RuntimeError("Not connected. Call connect() first.")

        # Search for unread messages
        _status, data = self._imap.search(None, "UNSEEN")
        if not data or not data[0]:
            return []

        message_nums = data[0].split()
        results: list[FetchedEmail] = []

        for num in message_nums:
            _status, msg_data = self._imap.fetch(num, "(RFC822)")
            if not msg_data or not msg_data[0]:
                continue

            raw = msg_data[0][1]
            msg = email.message_from_bytes(raw, policy=email.policy.default)
            fetched = self._parse_message(msg)
            if fetched:
                results.append(fetched)

        return results

    def mark_as_read(self, message_id: str) -> None:
        """Mark a message as read by its Message-ID header.

        We search by Message-ID header to find the IMAP sequence number,
        then set the \\Seen flag.
        """
        if not self._imap:
            raise RuntimeError("Not connected.")

        # Search by Message-ID header
        _status, data = self._imap.search(
            None, f'HEADER Message-ID "{message_id}"'
        )
        if data and data[0]:
            for num in data[0].split():
                self._imap.store(num, "+FLAGS", "\\Seen")

    def _parse_message(self, msg: EmailMessage) -> FetchedEmail | None:
        message_id = msg.get("Message-ID", "")
        if not message_id:
            return None

        subject = msg.get("Subject", "")
        sender = msg.get("From", "")
        date = msg.get("Date", "")

        body_text = ""
        body_html = ""
        attachments: list[EmailAttachment] = []

        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                disposition = str(part.get("Content-Disposition", ""))

                if "attachment" in disposition:
                    payload = part.get_payload(decode=True)
                    if payload:
                        attachments.append(
                            EmailAttachment(
                                filename=part.get_filename() or "attachment",
                                content_type=content_type,
                                data=payload,
                            )
                        )
                elif content_type == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload:
                        body_text = payload.decode("utf-8", errors="replace")
                elif content_type == "text/html":
                    payload = part.get_payload(decode=True)
                    if payload:
                        body_html = payload.decode("utf-8", errors="replace")
        else:
            content_type = msg.get_content_type()
            payload = msg.get_payload(decode=True)
            if payload:
                text = payload.decode("utf-8", errors="replace")
                if content_type == "text/html":
                    body_html = text
                else:
                    body_text = text

        return FetchedEmail(
            message_id=message_id,
            subject=subject,
            sender=sender,
            date=date,
            body_text=body_text,
            body_html=body_html,
            attachments=attachments,
        )
