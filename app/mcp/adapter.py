"""Интерфейс MCP-адаптера.

Определяет единый контракт для реального ЮKassa MCP и mock-сервера.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class MCPAdapter(ABC):
    """Абстрактный адаптер к платёжной системе."""

    @abstractmethod
    async def get_payments_list(
        self,
        limit: int = 100,
        date_from: str | None = None,
        date_to: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Получить список платежей с фильтрами."""

    @abstractmethod
    async def get_payment(self, payment_id: str) -> dict[str, Any]:
        """Получить один платёж по ID."""

    @abstractmethod
    async def create_invoice(
        self,
        amount: float,
        currency: str = "RUB",
        description: str = "",
        capture: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Создать счёт на оплату."""

    @abstractmethod
    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        """Получить информацию о счёте."""

    @abstractmethod
    async def create_refund(
        self,
        payment_id: str,
        amount: float,
        currency: str = "RUB",
        description: str = "",
    ) -> dict[str, Any]:
        """Создать возврат (хакатонная версия)."""

    @abstractmethod
    async def get_refund(self, refund_id: str) -> dict[str, Any]:
        """Получить информацию о возврате."""


def create_mcp_adapter(mode: str, token: str, subaccount_id: str | None = None) -> MCPAdapter:
    """Фабрика адаптеров."""
    if mode == "mock":
        from app.mcp.mock import MockMCPAdapter
        return MockMCPAdapter()
    if mode == "production":
        from app.mcp.yookassa import YooKassaMCPAdapter
        return YooKassaMCPAdapter(token=token, subaccount_id=subaccount_id)
    raise ValueError(f"Unknown MCP mode: {mode}")
