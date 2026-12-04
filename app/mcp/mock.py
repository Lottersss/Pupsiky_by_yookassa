"""Mock-MCP для разработки без токена ЮKassa."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from app.mcp.adapter import MCPAdapter


class MockMCPAdapter(MCPAdapter):
    """Заглушка с тестовыми данными. Имитирует API ЮKassa."""

    def __init__(self) -> None:
        self._payments: list[dict[str, Any]] = []
        self._invoices: dict[str, dict[str, Any]] = {}
        self._refunds: dict[str, dict[str, Any]] = {}
        self._seed_data()

    def _seed_data(self) -> None:
        """Наполнить базу тестовыми платежами."""
        now = datetime.now()
        test_payments = [
            {
                "id": f"test-{i:04d}",
                "status": "succeeded",
                "amount": {"value": str(2400.00), "currency": "RUB"},
                "description": f"Оплата подписки — {name}",
                "created_at": (now - timedelta(days=i)).isoformat(),
                "capture": True,
                "metadata": {"client_name": name},
            }
            for i, name in enumerate([
                "Анна", "Борис", "Виктория", "Григорий", "Дарья",
                "Елена", "Жанна", "Зинаида", "Иван", "Кристина",
            ])
        ]
        # Добавить несколько «зависших»
        test_payments.append({
            "id": "test-0099",
            "status": "waiting_for_payment",
            "amount": {"value": "3500.00", "currency": "RUB"},
            "description": "Оплата продления — Анна",
            "created_at": (now - timedelta(hours=2)).isoformat(),
            "capture": True,
            "metadata": {"client_name": "Анна"},
        })
        test_payments.append({
            "id": "test-0098",
            "status": "canceled",
            "amount": {"value": "1200.00", "currency": "RUB"},
            "description": "Оплата разового доступа — Олег",
            "created_at": (now - timedelta(hours=5)).isoformat(),
            "capture": True,
            "metadata": {"client_name": "Олег"},
        })
        self._payments = test_payments

    # ── get_payments_list ──────────────────────────────────────────

    async def get_payments_list(
        self,
        limit: int = 100,
        date_from: str | None = None,
        date_to: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        items = self._payments[:]
        if date_from:
            items = [p for p in items if p["created_at"] >= date_from]
        if date_to:
            items = [p for p in items if p["created_at"] <= date_to]
        if status:
            items = [p for p in items if p["status"] == status]
        items = items[:limit]
        return {"items": items, "limit": limit}

    # ── get_payment ────────────────────────────────────────────────

    async def get_payment(self, payment_id: str) -> dict[str, Any]:
        for p in self._payments:
            if p["id"] == payment_id:
                return p
        return {"id": payment_id, "error": "Payment not found"}

    # ── create_invoice ─────────────────────────────────────────────

    async def create_invoice(
        self,
        amount: float,
        currency: str = "RUB",
        description: str = "",
        capture: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        invoice_id = f"inv-{uuid.uuid4().hex[:8]}"
        invoice = {
            "id": invoice_id,
            "status": "pending",
            "amount": {"value": str(amount), "currency": currency},
            "description": description,
            "payment_url": f"https://test.yookassa.ru/pay/{invoice_id}",
            "created_at": datetime.now().isoformat(),
            "metadata": metadata or {},
        }
        self._invoices[invoice_id] = invoice
        return invoice

    # ── get_invoice ────────────────────────────────────────────────

    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        return self._invoices.get(invoice_id, {"error": "Invoice not found"})

    # ── create_refund (hackathon only) ─────────────────────────────

    async def create_refund(
        self,
        payment_id: str,
        amount: float,
        currency: str = "RUB",
        description: str = "",
    ) -> dict[str, Any]:
        refund_id = f"ref-{uuid.uuid4().hex[:8]}"
        refund = {
            "id": refund_id,
            "payment_id": payment_id,
            "status": "pending",
            "amount": {"value": str(amount), "currency": currency},
            "description": description,
            "created_at": datetime.now().isoformat(),
        }
        self._refunds[refund_id] = refund
        return refund

    # ── get_refund ─────────────────────────────────────────────────

    async def get_refund(self, refund_id: str) -> dict[str, Any]:
        return self._refunds.get(refund_id, {"error": "Refund not found"})
