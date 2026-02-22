"""Zoho Books API client with OAuth 2.0 token management."""
from __future__ import annotations

from pathlib import Path

import httpx

from config import cfg

ZOHO_ACCOUNTS_URL = "https://accounts.zoho.com/oauth/v2/token"
ZOHO_BOOKS_API = "https://www.zohoapis.com/books/v3"


class ZohoClient:
    def __init__(self):
        self._access_token: str | None = None
        self._http = httpx.AsyncClient(timeout=30)

    async def authenticate(self) -> None:
        """Refresh the OAuth access token using the stored refresh token."""
        resp = await self._http.post(
            ZOHO_ACCOUNTS_URL,
            data={
                "refresh_token": cfg.zoho_refresh_token,
                "client_id": cfg.zoho_client_id,
                "client_secret": cfg.zoho_client_secret,
                "grant_type": "refresh_token",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        if "access_token" not in data:
            raise RuntimeError(f"Zoho auth failed: {data}")
        self._access_token = data["access_token"]

    @property
    def _headers(self) -> dict:
        if not self._access_token:
            raise RuntimeError("Not authenticated. Call authenticate() first.")
        return {
            "Authorization": f"Zoho-oauthtoken {self._access_token}",
        }

    @property
    def _params(self) -> dict:
        return {"organization_id": cfg.zoho_organization_id}

    async def search_expenses(
        self,
        amount: str | None = None,
        date: str | None = None,
        vendor: str | None = None,
    ) -> list[dict]:
        """Search expenses in Zoho Books.

        Args:
            amount: Filter by amount (string, e.g. "14.99")
            date: Filter by date (YYYY-MM-DD)
            vendor: Filter by vendor/merchant name
        """
        params = {**self._params}
        if amount:
            params["amount"] = amount
        if date:
            params["date"] = date
        if vendor:
            params["vendor_name"] = vendor

        resp = await self._http.get(
            f"{ZOHO_BOOKS_API}/expenses",
            headers=self._headers,
            params=params,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("expenses", [])

    async def create_expense(
        self,
        amount: str,
        date: str,
        vendor: str,
        description: str,
        currency: str = "GBP",
    ) -> dict:
        """Create a new expense record in Zoho Books."""
        payload = {
            "date": date,
            "amount": float(amount),
            "vendor_name": vendor,
            "description": description,
            "currency_code": currency,
        }
        resp = await self._http.post(
            f"{ZOHO_BOOKS_API}/expenses",
            headers=self._headers,
            params=self._params,
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("expense", data)

    async def attach_receipt(self, expense_id: str, file_path: Path) -> dict:
        """Attach a receipt file to an existing expense."""
        with open(file_path, "rb") as f:
            resp = await self._http.post(
                f"{ZOHO_BOOKS_API}/expenses/{expense_id}/receipt",
                headers=self._headers,
                params=self._params,
                files={"receipt": (file_path.name, f)},
            )
        resp.raise_for_status()
        return resp.json()

    async def add_comment(self, expense_id: str, comment: str) -> dict:
        """Add a comment/note to an expense."""
        resp = await self._http.post(
            f"{ZOHO_BOOKS_API}/expenses/{expense_id}/comments",
            headers=self._headers,
            params=self._params,
            json={"description": comment},
        )
        resp.raise_for_status()
        return resp.json()

    async def close(self):
        await self._http.aclose()
