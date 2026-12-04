"""Согласование рискованных действий оператором."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from app.models import ActionKind, SafetyCheckResult

logger = logging.getLogger(__name__)


class ApprovalManager:
    """Управляет запросами подтверждения критических действий."""

    def __init__(self) -> None:
        self._pending: dict[str, dict[str, Any]] = {}

    def needs_approval(self, result: SafetyCheckResult) -> bool:
        """Возвращает True, если действие требует подтверждения."""
        return result.requires_approval or not result.passed

    def approve(self, action_id: str, operator: str) -> None:
        """Зафиксировать подтверждение."""
        entry = self._pending.pop(action_id, None)
        if entry:
            entry["approved"] = True
            entry["approved_by"] = operator
            entry["approved_at"] = datetime.now().isoformat()
            logger.info("Action %s approved by %s", action_id, operator)

    def reject(self, action_id: str, operator: str, reason: str = "") -> None:
        """Отклонить действие."""
        entry = self._pending.pop(action_id, None)
        if entry:
            entry["approved"] = False
            entry["approved_by"] = operator
            entry["rejected_at"] = datetime.now().isoformat()
            logger.info("Action %s rejected by %s: %s", action_id, operator, reason)

    def log_action(
        self,
        kind: ActionKind,
        details: str,
        requires_approval: bool = False,
    ) -> str:
        """Записать действие в журнал."""
        action_id = f"act-{datetime.now().strftime('%Y%m%d%H%M%S')}-{id(self) % 10000}"
        entry = {
            "id": action_id,
            "timestamp": datetime.now().isoformat(),
            "action": kind.value,
            "details": details,
            "requires_approval": requires_approval,
            "approved": None,
        }
        self._pending[action_id] = entry
        logger.info("Logged action %s: %s", action_id, details)
        return action_id
