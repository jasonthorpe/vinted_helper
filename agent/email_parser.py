"""Claude-based email parser that extracts structured receipt data."""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

import anthropic

from config import cfg
from email_poller.base import FetchedEmail

PARSE_SYSTEM_PROMPT = """You are a receipt/expense email parser. Given an email, extract structured expense data.

You MUST respond by calling the `record_expense` tool with the extracted data. If the email is not an expense/receipt email, call `record_expense` with vendor set to "unknown" and confidence set to 0.0.

Guidelines:
- vendor: The company name (e.g. "Uber", "Trainline", "Anthropic", "Cursor")
- vendor_key: Lowercase slug of the vendor (e.g. "uber", "trainline", "anthropic", "cursor")
- amount: The total amount as a string (e.g. "14.99")
- currency: ISO 4217 code (e.g. "GBP", "USD", "EUR")
- expense_date: YYYY-MM-DD format
- description: Brief human-readable summary of the expense
- order_id: Any order/trip/invoice/booking reference number
- has_pdf_attachment: Whether the email has a PDF attachment (will be told separately)
- receipt_url: If the email body contains a direct link to view/download the receipt
- confidence: 0.0 to 1.0 how confident you are this is a valid expense email
"""

PARSE_TOOL = {
    "name": "record_expense",
    "description": "Record the parsed expense data from the email",
    "input_schema": {
        "type": "object",
        "properties": {
            "vendor": {
                "type": "string",
                "description": "Company/vendor name",
            },
            "vendor_key": {
                "type": "string",
                "description": "Lowercase slug identifier for the vendor",
            },
            "amount": {
                "type": "string",
                "description": "Total amount as a decimal string",
            },
            "currency": {
                "type": "string",
                "description": "ISO 4217 currency code",
            },
            "expense_date": {
                "type": "string",
                "description": "Date in YYYY-MM-DD format",
            },
            "description": {
                "type": "string",
                "description": "Brief human-readable summary",
            },
            "order_id": {
                "type": ["string", "null"],
                "description": "Order/trip/invoice reference number",
            },
            "has_pdf_attachment": {
                "type": "boolean",
                "description": "Whether email has a PDF receipt attached",
            },
            "receipt_url": {
                "type": ["string", "null"],
                "description": "Direct URL to view/download receipt if found in email",
            },
            "confidence": {
                "type": "number",
                "description": "Confidence score 0.0 to 1.0",
            },
        },
        "required": [
            "vendor",
            "vendor_key",
            "amount",
            "currency",
            "expense_date",
            "description",
            "has_pdf_attachment",
            "confidence",
        ],
    },
}


@dataclass
class ParsedReceipt:
    vendor: str
    vendor_key: str
    amount: Decimal
    currency: str
    expense_date: str
    description: str
    order_id: str | None
    has_pdf_attachment: bool
    receipt_url: str | None
    confidence: float


class EmailParser:
    def __init__(self):
        self.client = anthropic.Anthropic(api_key=cfg.anthropic_api_key)

    def parse(self, email: FetchedEmail) -> ParsedReceipt:
        has_pdf = any(
            a.content_type == "application/pdf" for a in email.attachments
        )

        # Build the user message with email content
        body = email.body_text or email.body_html or "(empty body)"
        # Truncate very long emails to stay within token limits
        if len(body) > 15000:
            body = body[:15000] + "\n... (truncated)"

        user_content = (
            f"Parse this email for expense/receipt data.\n\n"
            f"From: {email.sender}\n"
            f"Subject: {email.subject}\n"
            f"Date: {email.date}\n"
            f"Has PDF attachment: {has_pdf}\n"
            f"Number of attachments: {len(email.attachments)}\n\n"
            f"--- Email Body ---\n{body}"
        )

        response = self.client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            system=PARSE_SYSTEM_PROMPT,
            tools=[PARSE_TOOL],
            tool_choice={"type": "tool", "name": "record_expense"},
            messages=[{"role": "user", "content": user_content}],
        )

        # Extract the tool use result
        for block in response.content:
            if block.type == "tool_use" and block.name == "record_expense":
                data = block.input
                return ParsedReceipt(
                    vendor=data["vendor"],
                    vendor_key=data["vendor_key"],
                    amount=Decimal(str(data.get("amount", "0"))),
                    currency=data.get("currency", "GBP"),
                    expense_date=data.get("expense_date", ""),
                    description=data.get("description", ""),
                    order_id=data.get("order_id"),
                    has_pdf_attachment=data.get("has_pdf_attachment", has_pdf),
                    receipt_url=data.get("receipt_url"),
                    confidence=float(data.get("confidence", 0.0)),
                )

        raise RuntimeError("Claude did not return a tool_use response")
