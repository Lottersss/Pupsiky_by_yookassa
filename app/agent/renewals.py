"""Модуль 2: Продления и дебиторка — планировщик напоминаний."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from app.config import ClientConfig
from app.database import get_due_subscriptions, get_reminders_count_for_client, log_action
from app.llm.gigachat import GigaChatAdapter
from app.mcp.adapter import MCPAdapter
from app.safety.checker import SafetyChecker
from app.safety.approval import ApprovalManager
from app.models import ActionKind

logger = logging.getLogger(__name__)

TONE_SYSTEM_PROMPT = (
    "Ты — менеджер по работе с клиентами.\n"
    "Определи тон напоминания об оплате на основе контекста.\n"
    "Верни JSON: {\"tone\": \"polite\"|\"firm\"|\"urgent\", \"message\": \"текст напоминания\"}\n"
    "Критерии:\n"
    "- polite: первая рассылка, клиент обычно платит вовремя\n"
    "- firm: напоминание второе, прошло более 3 дней\n"
    "- urgent: напоминание третье, счёт просрочен, клиент часто задерживает"
)


class RenewalsAgent:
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
        self._llm = GigaChatAdapter(
            credentials=config.llm.credentials,
            api_key=config.llm.api_key,
            model=config.llm.model,
            verify_ssl_certs=config.llm.verify_ssl_certs,
            system_prompt=config.llm.system_prompt,
        )

    async def process_due_subscriptions(self) -> dict[str, Any]:
        subscriptions = get_due_subscriptions()
        if not subscriptions:
            return {"processed": 0, "results": [], "message": "Нет подписок с истекающим сроком"}

        results = [await self._process_one(sub) for sub in subscriptions]
        return {"processed": len(results), "results": results}

    async def handle_payment_failure(self, payment_id: str) -> dict[str, Any]:
        payment = await self._mcp.get_payment(payment_id)
        amount_str = payment.get("amount", {}).get("value", "0")
        description = payment.get("description", "Продление")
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
        invoice = await self._mcp.get_invoice(invoice_id)
        client_name = invoice.get("metadata", {}).get("client_name", "клиент")

        template = self._config.scheduler.reminder_template

        if self._llm.is_ready:
            try:
                amount = invoice.get("amount", {}).get("value", "0")
                days_overdue = self._calc_days_overdue(invoice)
                user_prompt = (
                    f"Клиент: {client_name}\n"
                    f"Сумма счёта: {amount} ₽\n"
                    f"Дней просрочки: {days_overdue}\n"
                    f"Номер напоминания: {self._get_reminder_count(client_name)}\n"
                    f"Определи тон и составь текст напоминания."
                )
                messages = [
                    {"role": "system", "content": TONE_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ]
                raw = self._llm.chat(messages, temperature=0.5, max_tokens=200)
                llm_data = json.loads(raw)
                llm_message = llm_data.get("message")
                if llm_message:
                    template = llm_message
                tone = llm_data.get("tone", tone)
            except Exception as e:
                logger.warning("LLM выбор тона не удалась: %s", e)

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

    def _calc_days_overdue(self, invoice: dict[str, Any]) -> int:
        created = invoice.get("created_at", "")
        if not created:
            return 0
        try:
            created_dt = datetime.fromisoformat(created)
            return max(0, (datetime.now() - created_dt).days)
        except (ValueError, TypeError):
            return 0

    def _get_reminder_count(self, client_name: str) -> int:
        return get_reminders_count_for_client(client_name)

    async def _process_one(self, sub: dict[str, Any]) -> dict[str, Any]:
        client_name = sub["client_name"]
        tariff_name = sub["tariff_name"]
        amount = sub["amount"]

        safety = await self._safety.check_invoice(
            amount=amount,
            description=f"Продление — {tariff_name}",
            tariff_name=tariff_name,
        )

        if self._approval.needs_approval(safety):
            action_id = self._approval.log_action(
                ActionKind.invoice_created,
                f"Продление {client_name} требует подтверждения",
                requires_approval=True,
            )
            return {
                "client": client_name,
                "tariff": tariff_name,
                "status": "requires_approval",
                "action_id": action_id,
                "issues": safety.issues,
            }

        invoice = await self._mcp.create_invoice(
            amount=amount,
            description=f"Продление — {tariff_name} — {client_name}",
            metadata={"client_name": client_name, "tariff_name": tariff_name},
        )

        log_action(
            ActionKind.invoice_created.value,
            f"Счёт {invoice['id']} для {client_name}",
        )

        reminder_result = await self.send_reminder(invoice["id"], tone="polite")

        return {
            "client": client_name,
            "tariff": tariff_name,
            "invoice_id": invoice["id"],
            "payment_url": invoice.get("payment_url"),
            "reminder": reminder_result,
        }
