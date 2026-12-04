"""Модуль 2: Продления и дебиторка — планировщик напоминаний."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from app.config import ClientConfig
from app.database import get_due_subscriptions, get_reminders_count_for_client, log_action, log_reminder
from app.llm.gigachat import GigaChatAdapter
from app.mcp.adapter import MCPAdapter
from app.safety.checker import SafetyChecker
from app.safety.approval import ApprovalManager
from app.models import ActionKind

logger = logging.getLogger(__name__)

# Промпт для выбора тона напоминания
TONE_SYSTEM_PROMPT = """Ты — менеджер по работе с клиентами.
Определи тон напоминания об оплате на основе контекста.
Верни JSON: {"tone": "polite"|"firm"|"urgent", "message": "текст напоминания"}
Критерии:
- polite: первая рассылка, клиент обычно платит вовремя
- firm: напоминание второе, прошло более 3 дней
- urgent: напоминание третье, счёт просрочен, клиент часто задерживает"""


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
        self._llm = GigaChatAdapter(
            credentials=config.llm.credentials,
            api_key=config.llm.api_key,
            model=config.llm.model,
            verify_ssl_certs=config.llm.verify_ssl_certs,
            system_prompt=config.llm.system_prompt,
        )

    async def process_due_subscriptions(self) -> dict[str, Any]:
        """Обработать подписки с истекающим сроком из БД."""
        subscriptions = get_due_subscriptions()

        if not subscriptions:
            return {"processed": 0, "results": [], "message": "Нет подписок с истекающим сроком"}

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
        """Отправить напоминание об оплате с LLM-выбором тона."""
        invoice = await self._mcp.get_invoice(invoice_id)
        client_name = invoice.get("metadata", {}).get("client_name", "клиент")

        # LLM определяет тон и формирует текст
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
                import json
                llm_data = json.loads(raw)
                tone = llm_data.get("tone", tone)
                template = llm_data.get("message", template)
            except Exception as e:
                logger.warning("LLM выбор тона не удалась, используем fallback: %s", e)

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

    def _calc_days_overdue(self, invoice: dict[str, Any]) -> int:
        """Вычислить дни просрочки счёта."""
        created = invoice.get("created_at", "")
        if not created:
            return 0
        try:
            created_dt = datetime.fromisoformat(created)
            return max(0, (datetime.now() - created_dt).days)
        except (ValueError, TypeError):
            return 0

    def _get_reminder_count(self, client_name: str) -> int:
        """Считать количество отправленных напоминаний для клиента."""
        return get_reminders_count_for_client(client_name)

    # ── Internal ───────────────────────────────────────────────────

    async def _process_one(self, sub: dict[str, Any]) -> dict[str, Any]:
        """Обработать одну подписку: выставить счёт, проверить safety, отправить."""
        client_name = sub["client_name"]
        tariff_name = sub["tariff_name"]
        amount = sub["amount"]

        # 1. Safety-проверка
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

        # 2. Выставить счёт через MCP
        invoice = await self._mcp.create_invoice(
            amount=amount,
            description=f"Продление — {tariff_name} — {client_name}",
            metadata={"client_name": client_name, "tariff_name": tariff_name},
        )

        # 3. Записать в БД
        log_action(
            ActionKind.invoice_created.value,
            f"Счёт {invoice['id']} для {client_name}",
        )

        # 4. Отправить напоминание (LLM выберет тон)
        reminder_result = await self.send_reminder(invoice["id"], tone="polite")

        return {
            "client": client_name,
            "tariff": tariff_name,
            "invoice_id": invoice["id"],
            "payment_url": invoice.get("payment_url"),
            "reminder": reminder_result,
        }

    def _load_due_subscriptions(self) -> list[dict[str, Any]]:
        """Загрузить подписки с истекающим сроком из БД."""
        return get_due_subscriptions()
