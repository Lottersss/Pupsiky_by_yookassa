"""Модуль 1: Детектив — ищет платёж и объясняет статус."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from app.config import ClientConfig
from app.mcp.adapter import MCPAdapter
from app.models import DetectiveResponse, PaymentMatch

logger = logging.getLogger(__name__)


class DetectiveAgent:
    """Агент «Детектив»: отвечает на «я заплатил, а доступа нет»."""

    def __init__(self, mcp: MCPAdapter, config: ClientConfig) -> None:
        self._mcp = mcp
        self._config = config

    async def investigate(self, query: str, client_name: str) -> DetectiveResponse:
        """Разобрать обращение и вернуть диагноз."""
        # 1. Извлекаем фильтры из свободного текста через LLM
        filters = self._extract_filters(query, client_name)

        # 2. Запрашиваем платежи через MCP
        payments = await self._mcp.get_payments_list(**filters)

        # 3. Анализируем и формируем диагноз через LLM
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
        """Извлекаем из текста дату, сумму, статус.

        В продакшене здесь вызов GigaChat с системным промптом:
        "Извлеките из запроса параметры: date_from, date_to, amount, status.
        Верните JSON."
        """
        filters: dict[str, Any] = {"limit": 50}
        now = datetime.now()

        # Базовый фильтр: имя клиента
        # MCP mock хранит client_name в metadata
        # В реальном API — возможно, отдельное поле

        # Диапазон: последние 7 дней по умолчанию
        filters["date_from"] = (now - timedelta(days=7)).isoformat()
        filters["date_to"] = now.isoformat()

        # Простой эвристический парсинг сумм (до LLM)
        import re
        amount_match = re.search(r"(\d[\d\s]*)\s*(?:руб|₽|RUB)", query, re.IGNORECASE)
        if amount_match:
            # Очистим пробелы из числа
            val = amount_match.group(1).replace(" ", "")
            try:
                filters["amount_hint"] = float(val)
            except ValueError:
                pass

        logger.info("Extracted filters: %s", filters)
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
        """Формируем диагноз простыми словами.

        В продакшене — вызов LLM. Здесь — эвристическая логика.
        """
        if not matches:
            return "Платежей за последние 7 дней не найдено. Проверьте, правильно ли указано имя клиента или сумма."

        # Берём самый свежий платёж
        latest = matches[0]
        status = latest.status or "unknown"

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
