"""Abstract email poller interface."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class EmailAttachment:
    filename: str
    content_type: str
    data: bytes


@dataclass
class FetchedEmail:
    message_id: str
    subject: str
    sender: str
    date: str
    body_text: str
    body_html: str
    attachments: list[EmailAttachment] = field(default_factory=list)


class EmailPoller(Protocol):
    def connect(self) -> None: ...
    def disconnect(self) -> None: ...
    def fetch_unread(self) -> list[FetchedEmail]: ...
    def mark_as_read(self, message_id: str) -> None: ...
