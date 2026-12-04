"""Модуль 1: Детектив — ищет платёж и объясняет статус."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from app.config import ClientConfig
from app.database import get_due_subscriptions
from app.llm.gigachat import GigaChatAdapter
from app.mcp.adapter import MCPAdapter
from app.models import DetectiveResponse, PaymentMatch

logger = logging.getLogger(__name__)

# Системный промпт для экстракции параметров из текста
EXTRACT_SYSTEM_PROMPT = """Ты — помощник по извлечению параметров из запросов клиентов.
Извлеки из текста запроса следующие параметры и верни JSON:
- date_from: строка ISO (по умолчанию 7 дней назад)
- date_to: строка ISO (по умолчанию сейчас)
- status: статус платежа (succeeded/waiting_for_payment/canceled) или null
- amount_hint: сумма в рублях (число) или null
- client_name: имя клиента (строка) или null

Верни ТОЛЬКО JSON, без объяснений. Пример:
{"date_from": "2024-12-01T00:00:00", "date_to": "2024-12-05T23:59:59", "status": null, "amount_hint": 2400, "client_name": "Анна"}"""

# Системный промпт для формирования диагноза
DIAGNOSIS_SYSTEM_PROMPT = """Ты — оператор поддержки платёжной системы.
Объясни клиенту простыми словами, что случилось с его платёжом.
Не используй технические термины. Будь вежлив и краток (2-3 предложения).
Если платёж оплачен — скажи, что проблема в синхронизации доступа.
Если платёж ожидает оплаты — скажи, что клиент не завершил оплату.
Если платёж отменён — предложи создать новый счёт."""


class DetectiveAgent:
    """Агент «Детектив»: отвечает на «я заплатил, а доступа нет»."""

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
        """Разобрать обращение и вернуть диагноз."""
        # 1. Извлекаем фильтры из свободного текста через LLM
        filters = self._extract_filters(query, client_name)

        # 2. Фильтруем по client_name из LLM или из аргумента
        target_client = filters.get("client_name") or client_name

        # 3. Запрашиваем платежи через MCP
        payments = await self._mcp.get_payments_list(**filters)

        # 4. Фильтруем по клиенту (mock хранит client_name в metadata)
        if target_client:
            payments["items"] = [
                p for p in payments.get("items", [])
                if p.get("metadata", {}).get("client_name", "").lower() == target_client.lower()
            ]

        # 5. Анализируем и формируем диагноз через LLM
        matches: list[PaymentMatch] = []
        for p in payments.get("items", []):
            matches.append(self._build_match(p))

        diagnosis = self._generate_diagnosis(matches, query)
        action = self._suggest_action(matches)

        return DetectiveResponse(
            found=len(matches) > 0,
            matches=matches,
            diagnosis=diagnosis,
            suggested_action=action,
        )

    # ── LLM-экстракция фильтров ───────────────────────────────────

    def _extract_filters(self, query: str, client_name: str) -> dict[str, Any]:
        """Извлекаем из текста дату, сумму, статус через LLM.

        Если GigaChat недоступен — fallback на regex.
        """
        filters: dict[str, Any] = {"limit": 50}
        now = datetime.now()
        filters["date_from"] = (now - timedelta(days=7)).isoformat()
        filters["date_to"] = now.isoformat()

        # Сначала пробуем regex (быстро, без LLM)
        amount_match = re.search(r"(\d[\d\s]*)\s*(?:руб|₽|RUB)", query, re.IGNORECASE)
        if amount_match:
            val = amount_match.group(1).replace(" ", "")
            try:
                filters["amount_hint"] = float(val)
            except ValueError:
                pass

        # Затем уточняем через LLM
        if self._llm.is_ready:
            try:
                user_prompt = (
                    f"Клиент: «{query}»\nИмя клиента: {client_name}\n"
                    f"Верни JSON с параметрами для поиска платежа."
                )
                messages = [
                    {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ]
                raw = self._llm.chat(messages, temperature=0.1, max_tokens=200)
                parsed = json.loads(raw)
                if "date_from" in parsed:
                    filters["date_from"] = parsed["date_from"]
                if "date_to" in parsed:
                    filters["date_to"] = parsed["date_to"]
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

    # ── Формирование результатов ───────────────────────────────────

    def _build_match(self, payment: dict[str, Any]) -> PaymentMatch:
        """Преобразуем запись MCP в PaymentMatch."""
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
            diagnosis="",  # заполняется ниже
            suggested_action="",
        )

    def _generate_diagnosis(self, matches: list[PaymentMatch], query: str) -> str:
        """Формируем диагноз: сначала LLM, fallback на эвристику."""
        if not matches:
            return "Платежей за последние 7 дней не найдено. Проверьте, правильно ли указано имя клиента или сумма."

        latest = matches[0]
        status = latest.status or "unknown"

        # Пробуем LLM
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

        # Fallback: эвристика
        if status == "succeeded":
            return (
                f"Платёж на {latest.amount:.2f} ₽ от {latest.created_at} "
                f"успешно оплачен. Проблема, вероятно, на стороне вашего сервиса — "
                f"проверьте синхронизацию доступа."
            )
        if status == "waiting_for_payment":
            return (
                f"Платёж на {latest.amount:.2f} ₽ создан, но ожидает оплаты. "
                f"Возможно, клиент не завершил оплату."
            )
        if status == "canceled":
            return (
                f"Платёж на {latest.amount:.2f} ₽ отменён. "
                f"Можно предложить клиенту создать новый счёт."
            )
        return f"Статус платежа: {status}. Требуется ручная проверка."

    def _suggest_action(self, matches: list[PaymentMatch]) -> str | None:
        """Рекомендуем действие."""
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
