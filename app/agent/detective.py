"""Модуль 1: Детектив — ищет платёж и объясняет статус."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from app.config import ClientConfig
from app.llm.gigachat import GigaChatAdapter
from app.mcp.adapter import MCPAdapter
from app.models import DetectiveResponse, PaymentMatch

logger = logging.getLogger(__name__)

EXTRACT_SYSTEM_PROMPT = (
    "Ты — помощник по извлечению параметров из запросов клиентов.\n"
    "Извлеки из текста запроса следующие параметры и верни JSON:\n"
    "- date_from: строка ISO (по умолчанию 7 дней назад)\n"
    "- date_to: строка ISO (по умолчанию сейчас)\n"
    "- status: статус платежа (succeeded/waiting_for_payment/canceled) или null\n"
    "- amount_hint: сумма в рублях (число) или null\n"
    "- client_name: имя клиента (строка) или null\n\n"
    "Верни ТОЛЬКО JSON, без объяснений. Пример:\n"
    '{"date_from": "2024-12-01T00:00:00", "date_to": "2024-12-05T23:59:59", "status": null, "amount_hint": 2400, "client_name": "Анна"}'
)

DIAGNOSIS_SYSTEM_PROMPT = (
    "Ты — оператор поддержки платёжной системы.\n"
    "Объясни клиенту простыми словами, что случилось с его платёжом.\n"
    "Не используй технические термины. Будь вежлив и краток (2-3 предложения).\n"
    "Если платёж оплачен — скажи, что проблема в синхронизации доступа.\n"
    "Если платёж ожидает оплаты — скажи, что клиент не завершил оплату.\n"
    "Если платёж отменён — предложи создать новый счёт."
)


class DetectiveAgent:
    def __init__(self, mcp: MCPAdapter, config: ClientConfig) -> None:
        self._mcp = mcp
        self._config = config
        self._llm = GigaChatAdapter(
            credentials=config.llm.credentials,
            api_key=config.llm.api_key,
            model=config.llm.model,
            verify_ssl_certs=config.llm.verify_ssl_certs,
            system_prompt=config.llm.system_prompt,
        )

    async def investigate(self, query: str, client_name: str) -> DetectiveResponse:
        filters = self._extract_filters(query, client_name)
        target_client = filters.get("client_name") or client_name
        payments = await self._mcp.get_payments_list(**filters)

        if target_client:
            payments["items"] = [
                p for p in payments.get("items", [])
                if p.get("metadata", {}).get("client_name", "").lower() == target_client.lower()
            ]

        matches: list[PaymentMatch] = [self._build_match(p) for p in payments.get("items", [])]
        diagnosis = self._generate_diagnosis(matches, query)
        action = self._suggest_action(matches)

        return DetectiveResponse(
            found=bool(matches),
            matches=matches,
            diagnosis=diagnosis,
            suggested_action=action,
        )

    def _extract_filters(self, query: str, client_name: str) -> dict[str, Any]:
        filters: dict[str, Any] = {"limit": 50}
        now = datetime.now()
        filters["date_from"] = (now - timedelta(days=7)).isoformat()
        filters["date_to"] = now.isoformat()

        amount_match = re.search(r"(\d[\d\s]*)\s*(?:руб|₽|RUB)", query, re.IGNORECASE)
        if amount_match:
            val = amount_match.group(1).replace(" ", "")
            try:
                filters["amount_hint"] = float(val)
            except ValueError:
                pass

        if self._llm.is_ready:
            try:
                user_prompt = f"Клиент: «{query}»\nИмя клиента: {client_name}\nВерни JSON с параметрами для поиска платежа."
                messages = [
                    {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ]
                raw = self._llm.chat(messages, temperature=0.1, max_tokens=200)
                parsed = json.loads(raw)
                for key in ("date_from", "date_to"):
                    if key in parsed:
                        filters[key] = parsed[key]
                if parsed.get("status"):
                    filters["status"] = parsed["status"]
                if parsed.get("amount_hint"):
                    filters["amount_hint"] = float(parsed["amount_hint"])
                if parsed.get("client_name"):
                    filters["client_name"] = parsed["client_name"]
                logger.info("LLM экстракция: %s", parsed)
            except Exception as e:
                logger.warning("LLM экстракция не удалась, используем regex: %s", e)

        return filters

    def _build_match(self, payment: dict[str, Any]) -> PaymentMatch:
        amount_str = payment.get("amount", {}).get("value", "0")
        try:
            amount = float(amount_str)
        except (ValueError, TypeError):
            amount = 0.0

        return PaymentMatch(
            payment_id=payment.get("id"),
            amount=amount,
            status=payment.get("status"),
            created_at=payment.get("created_at"),
            description=payment.get("description"),
            diagnosis="",
            suggested_action="",
        )

    def _generate_diagnosis(self, matches: list[PaymentMatch], query: str) -> str:
        if not matches:
            return "Платежей за последние 7 дней не найдено. Проверьте, правильно ли указано имя клиента или сумма."

        latest = matches[0]
        status = latest.status or "unknown"

        if self._llm.is_ready:
            try:
                payment_info = (
                    f"Платёж: {latest.payment_id or 'N/A'}, "
                    f"Сумма: {latest.amount:.2f} ₽, "
                    f"Статус: {status}, "
                    f"Дата: {latest.created_at or 'N/A'}, "
                    f"Описание: {latest.description or 'N/A'}"
                )
                user_prompt = (
                    f"Обращение клиента: «{query}»\n"
                    f"Найден платёж: {payment_info}\n"
                    f"Объясни клиенту простыми словами, что случилось."
                )
                messages = [
                    {"role": "system", "content": DIAGNOSIS_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ]
                return self._llm.chat(messages, temperature=0.5, max_tokens=300)
            except Exception as e:
                logger.warning("LLM диагностика не удалась, используем fallback: %s", e)

        if status == "succeeded":
            return f"Платёж на {latest.amount:.2f} ₽ от {latest.created_at} успешно оплачен. Проблема, вероятно, на стороне вашего сервиса — проверьте синхронизацию доступа."
        if status == "waiting_for_payment":
            return f"Платёж на {latest.amount:.2f} ₽ создан, но ожидает оплаты. Возможно, клиент не завершил оплату."
        if status == "canceled":
            return f"Платёж на {latest.amount:.2f} ₽ отменён. Можно предложить клиенту создать новый счёт."
        return f"Статус платежа: {status}. Требуется ручная проверка."

    def _suggest_action(self, matches: list[PaymentMatch]) -> str | None:
        if not matches:
            return "Создать новый счёт и отправить ссылку клиенту."

        latest = matches[0]
        if latest.status == "waiting_for_payment":
            return "Напомнить клиенту об оплате по существующей ссылке."
        if latest.status == "canceled":
            return "Создать новый счёт и отправить ссылку."
        if latest.status == "succeeded":
            return "Проверить синхронизацию доступа в вашем сервисе."
        return None
