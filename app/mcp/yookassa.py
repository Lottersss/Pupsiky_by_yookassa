"""Реальный MCP-адаптер для ЮKassa (боевой режим)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.mcp.adapter import MCPAdapter

logger = logging.getLogger(__name__)

# Базовый URL хакатонного MCP
MCP_BASE_URL = "https://mcp-hack.yookassa.ru/mcp"


class YooKassaMCPAdapter(MCPAdapter):
    """Адаптер к реальному ЮKassa MCP серверу."""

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

    def _call_tool(self, tool_name: str, params: dict[str, Any]) -> dict[str, Any]:
        """Вызвать инструмент MCP через HTTP POST."""
        # MCP-сервер хакатона ожидает POST /tools/{tool_name} с параметрами в теле
        # Если сервер другой — адаптировать здесь
        raise NotImplementedError(
            "Реальный MCP вызов требует настройки endpoint. "
            "Используйте mock до получения токена."
        )

    # ── get_payments_list ──────────────────────────────────────────

    async def get_payments_list(
        self,
        limit: int = 100,
        date_from: str | None = None,
        date_to: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if date_from:
            params["date_from"] = date_from
        if date_to:
            params["date_to"] = date_to
        if status:
            params["status"] = status
        if self._subaccount_id:
            params["subaccount_id"] = self._subaccount_id
        return await self._call_tool("get_payments_list", params)

    # ── get_payment ────────────────────────────────────────────────

    async def get_payment(self, payment_id: str) -> dict[str, Any]:
        return await self._call_tool("get_payment", {"payment_id": payment_id})

    # ── create_invoice ─────────────────────────────────────────────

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
            "capture": capture,
        }
        if metadata:
            params["metadata"] = metadata
        if self._subaccount_id:
            params["subaccount_id"] = self._subaccount_id
        return await self._call_tool("create_invoice", params)

    # ── get_invoice ────────────────────────────────────────────────

    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        return await self._call_tool("get_invoice", {"invoice_id": invoice_id})

    # ── create_refund (hackathon only) ─────────────────────────────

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
        if self._subaccount_id:
            params["subaccount_id"] = self._subaccount_id
        return await self._call_tool("create_refund", params)

    # ── get_refund ─────────────────────────────────────────────────

    async def get_refund(self, refund_id: str) -> dict[str, Any]:
        return await self._call_tool("get_refund", {"refund_id": refund_id})
