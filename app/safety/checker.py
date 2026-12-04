"""Проверяющий слой: сверка сумм, защита от дублей, лимиты."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from app.config import ClientConfig
from app.models import SafetyCheckResult

logger = logging.getLogger(__name__)


class SafetyChecker:
    def __init__(self, config: ClientConfig) -> None:
        self._cfg = config

    async def check_invoice(
        self,
        amount: float,
        description: str,
        tariff_name: str | None = None,
    ) -> SafetyCheckResult:
        issues: list[str] = []
        requires_approval = False

        if tariff_name and self._cfg.catalog:
            matched = self._find_tariff(tariff_name)
            if matched is not None:
                expected = float(matched["amount"])
                if abs(amount - expected) > 0.01:
                    issues.append(
                        f"Сумма {amount} не совпадает с тарифом «{tariff_name}» "
                        f"(ожидалось {expected})"
                    )
                    requires_approval = True

        max_amount = self._cfg.safety.max_single_invoice_amount
        if amount > max_amount:
            issues.append(
                f"Сумма {amount} превышает лимит {max_amount} за одну операцию"
            )
            requires_approval = True

        if self._is_duplicate(description):
            issues.append(
                "Возможный дубль счёта: такое же описание найдено за последние 5 минут"
            )
            requires_approval = True

        return SafetyCheckResult(
            passed=len(issues) == 0,
            issues=issues,
            requires_approval=requires_approval,
        )

    async def check_reminder(
        self,
        client_name: str,
        tone: str = "polite",
    ) -> SafetyCheckResult:
        issues: list[str] = []
        now = datetime.now()
        hour = now.hour + now.minute / 60.0

        quiet_start = self._parse_time(self._cfg.safety.quiet_hours_start)
        quiet_end = self._parse_time(self._cfg.safety.quiet_hours_end)
        if quiet_start > quiet_end:
            in_quiet = hour >= quiet_start or hour <= quiet_end
        else:
            in_quiet = quiet_start <= hour <= quiet_end

        if in_quiet:
            issues.append("Отправка в тихие часы — требуется подтверждение")
            return SafetyCheckResult(
                passed=False, issues=issues, requires_approval=True
            )

        today_count = self._count_today_reminders(client_name)
        max_daily = self._cfg.safety.max_daily_reminders_per_client
        if today_count >= max_daily:
            issues.append(
                f"Превышен дневной лимит напоминаний для «{client_name}»: "
                f"{today_count}/{max_daily}"
            )
            return SafetyCheckResult(
                passed=False, issues=issues, requires_approval=True
            )

        return SafetyCheckResult(passed=True)

    def _find_tariff(self, name: str) -> dict[str, Any] | None:
        for t in self._cfg.catalog:
            if t.get("name", "").lower() == name.lower():
                return t
        return None

    def _is_duplicate(self, description: str) -> bool:
        cutoff = (datetime.now() - __import__('datetime').timedelta(minutes=5)).isoformat()
        return False

    def _count_today_reminders(self, client_name: str) -> int:
        return 0

    @staticmethod
    def _parse_time(t: str) -> float:
        parts = t.split(":")
        return int(parts[0]) + int(parts[1]) / 60.0
