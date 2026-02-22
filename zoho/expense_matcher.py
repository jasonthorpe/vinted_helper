"""Logic for finding or creating matching expenses in Zoho Books."""
from __future__ import annotations

from pathlib import Path

from rich.console import Console

from agent.email_parser import ParsedReceipt
from zoho.client import ZohoClient

console = Console()


class ExpenseMatcher:
    def __init__(self, client: ZohoClient):
        self.client = client

    async def find_or_create_expense(self, parsed: ParsedReceipt) -> str:
        """Find an existing expense matching the parsed receipt, or create one.

        Returns the Zoho expense ID.
        """
        # Try to find by amount + date first
        expenses = await self.client.search_expenses(
            amount=str(parsed.amount),
            date=parsed.expense_date,
        )

        if expenses:
            # If multiple matches, prefer one with matching vendor name
            for exp in expenses:
                vendor_name = exp.get("vendor_name", "").lower()
                if parsed.vendor_key in vendor_name or parsed.vendor.lower() in vendor_name:
                    expense_id = exp["expense_id"]
                    console.print(
                        f"  Found matching Zoho expense: {expense_id} "
                        f"({exp.get('vendor_name', 'unknown')})"
                    )
                    return expense_id

            # Fall back to first match by amount+date
            expense_id = expenses[0]["expense_id"]
            console.print(
                f"  Found Zoho expense by amount+date: {expense_id}"
            )
            return expense_id

        # No match found - create new expense
        console.print("  No matching expense found, creating new one...")
        expense = await self.client.create_expense(
            amount=str(parsed.amount),
            date=parsed.expense_date,
            vendor=parsed.vendor,
            description=parsed.description,
            currency=parsed.currency,
        )
        expense_id = expense["expense_id"]
        console.print(f"  Created Zoho expense: {expense_id}")
        return expense_id

    async def attach_and_annotate(
        self,
        expense_id: str,
        receipt_path: Path,
        parsed: ParsedReceipt,
    ) -> None:
        """Attach receipt file and add a comment to the expense."""
        await self.client.attach_receipt(expense_id, receipt_path)
        console.print(f"  Attached receipt: {receipt_path.name}")

        comment = (
            f"Auto-attached by Receipt Agent.\n"
            f"Vendor: {parsed.vendor}\n"
            f"Amount: {parsed.amount} {parsed.currency}\n"
            f"Date: {parsed.expense_date}\n"
        )
        if parsed.order_id:
            comment += f"Reference: {parsed.order_id}\n"
        comment += f"Description: {parsed.description}"

        await self.client.add_comment(expense_id, comment)
        console.print("  Added expense comment.")
