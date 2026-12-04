"""Модуль 2: Продления и дебиторка — планировщик напоминаний."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from app.config import ClientConfig
from app.mcp.adapter import MCPAdapter
from app.safety.checker import SafetyChecker
from app.safety.approval import ApprovalManager
from app.models import ActionKind

logger = logging.getLogger(__name__)


class RenewalsAgent:
    """Агент «Продления»: выставляет счета и напоминает."""

    def __init__(
        self,
        mcp: MCPAdapter,
        config: ClientConfig,
        safety_checker: SafetyChecker,
        approval: ApprovalManager,
    ) -> None:
        self._mcp = mcp
        self._config = config
        self._safety = safety_checker
        self._approval = approval

    async def process_due_subscriptions(self) -> dict[str, Any]:
        """Обработать подписки с истекающим сроком."""
        # TODO: загрузить из БД подписки с next_due_date <= now
        subscriptions = self._load_due_subscriptions()

        results = []
        for sub in subscriptions:
            result = await self._process_one(sub)
            results.append(result)

        return {"processed": len(results), "results": results}

    async def handle_payment_failure(self, payment_id: str) -> dict[str, Any]:
        """Обработать неудачный платёж: выставить новый счёт."""
        # 1. Получить информацию о платеже
        payment = await self._mcp.get_payment(payment_id)

        # 2. Создать новый счёт
        amount_str = payment.get("amount", {}).get("value", "0")
        description = payment.get("description", "Продление")

        # 3. Проверить через safety-слой
        tariff = payment.get("metadata", {}).get("tariff_name")
        safety = await self._safety.check_invoice(
            amount=float(amount_str),
            description=description,
            tariff_name=tariff,
        )

        action_id = self._approval.log_action(
            ActionKind.invoice_created,
            f"Новый счёт для платежа {payment_id}",
            requires_approval=self._approval.needs_approval(safety),
        )

        if self._approval.needs_approval(safety):
            return {
                "status": "requires_approval",
                "action_id": action_id,
                "issues": safety.issues,
            }

        invoice = await self._mcp.create_invoice(
            amount=float(amount_str),
            description=description,
            metadata={"original_payment_id": payment_id},
        )

        self._approval.log_action(
            ActionKind.invoice_created,
            f"Счёт {invoice['id']} создан для {payment_id}",
        )

        return {
            "status": "invoice_created",
            "invoice_id": invoice["id"],
            "payment_url": invoice.get("payment_url"),
        }

    async def send_reminder(
        self,
        invoice_id: str,
        tone: str = "polite",
    ) -> dict[str, Any]:
        """Отправить напоминание об оплате."""
        invoice = await self._mcp.get_invoice(invoice_id)
        client_name = invoice.get("metadata", {}).get("client_name", "клиент")

        # Проверка safety
        safety = await self._safety.check_reminder(client_name, tone)
        action_id = self._approval.log_action(
            ActionKind.reminder_sent,
            f"Напоминание для счёта {invoice_id}",
            requires_approval=self._approval.needs_approval(safety),
        )

        if self._approval.needs_approval(safety):
            return {
                "status": "requires_approval",
                "action_id": action_id,
                "issues": safety.issues,
            }

        template = self._config.scheduler.reminder_template
        message = template.format(payment_link=invoice.get("payment_url", ""))

        self._approval.log_action(
            ActionKind.reminder_sent,
            f"Напоминание отправлено: {message}",
        )

        return {
            "status": "sent",
            "message": message,
            "tone": tone,
        }

    # ── Internal ───────────────────────────────────────────────────

    def _load_due_subscriptions(self) -> list[dict[str, Any]]:
        """Загрузить подписки с истекающим сроком из БД.

        TODO: реальный запрос к SQLite.
        """
        # Mock-данные для демонстрации
        return [
            {
                "id": 1,
                "client_name": "Анна",
                "tariff_name": "Базовый",
                "amount": 2400.0,
                "next_due_date": datetime.now().isoformat(),
                "status": "active",
            },
        ]
