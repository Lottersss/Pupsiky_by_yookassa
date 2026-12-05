"""Реальный MCP-адаптер для ЮKassa (боевой режим)."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

import httpx

from app.mcp.adapter import MCPAdapter

logger = logging.getLogger(__name__)

MCP_BASE_URL = "https://mcp.yookassa.ru/hackathon"


class YooKassaMCPAdapter(MCPAdapter):
    def __init__(self, token: str, subaccount_id: str | None = None) -> None:
        self._token = token
        self._subaccount_id = subaccount_id
        self._client = httpx.AsyncClient(
            base_url=MCP_BASE_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    async def _call_tool(self, tool_name: str, params: dict[str, Any]) -> dict[str, Any]:
        body = {"params": params}
        if self._subaccount_id:
            body["subaccount_id"] = self._subaccount_id

        resp = await self._client.post(f"/tools/{tool_name}", json=body)
        resp.raise_for_status()
        return resp.json()

    async def get_payments_list(
        self,
        limit: int = 100,
        date_from: str | None = None,
        date_to: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if date_from:
            params["created_at_gte"] = date_from
        if date_to:
            params["created_at_lte"] = date_to
        if status:
            params["status"] = status
        return await self._call_tool("get_payments", params)

    async def get_payment(self, payment_id: str) -> dict[str, Any]:
        return await self._call_tool("get_payment", {"id": payment_id})

    async def create_invoice(
        self,
        amount: float,
        currency: str = "RUB",
        description: str = "",
        capture: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "amount": {"value": str(amount), "currency": currency},
            "description": description,
            "cart": [{"description": description, "price": {"value": str(amount), "currency": currency}, "quantity": 1}],
            "expires_at": (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        }
        if metadata:
            params["metadata"] = metadata
        return await self._call_tool("create_invoice", params)

    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        return await self._call_tool("get_invoice", {"id": invoice_id})

    async def create_refund(
        self,
        payment_id: str,
        amount: float,
        currency: str = "RUB",
        description: str = "",
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "payment_id": payment_id,
            "amount": {"value": str(amount), "currency": currency},
            "description": description,
        }
        return await self._call_tool("create_refund", params)

    async def get_refund(self, refund_id: str) -> dict[str, Any]:
        return await self._call_tool("get_refund", {"id": refund_id})
