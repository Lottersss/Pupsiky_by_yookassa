"""Тесты safety-слоя и MCP-адаптера."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Добавляем корень проекта в sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_config
from app.mcp.mock import MockMCPAdapter
from app.safety.checker import SafetyChecker
from app.safety.approval import ApprovalManager
from app.models import ActionKind, SafetyCheckResult


async def test_mock_mcp():
    """Проверить, что mock-адаптер возвращает данные."""
    mcp = MockMCPAdapter()
    payments = await mcp.get_payments_list(limit=5)
    assert len(payments["items"]) == 5
    assert payments["items"][0]["status"] in ("succeeded", "waiting_for_payment", "canceled")

    payment = await mcp.get_payment(payments["items"][0]["id"])
    assert payment["id"] == payments["items"][0]["id"]

    invoice = await mcp.create_invoice(
        amount=2400.0,
        description="Тестовый счёт",
    )
    assert invoice["id"].startswith("inv-")
    assert "payment_url" in invoice

    print("✅ test_mock_mcp passed")


async def test_safety_checker():
    """Проверить safety-правила."""
    config = load_config(Path(__file__).parent.parent / "config" / "mock.yaml")
    checker = SafetyChecker(config)

    # Проход: корректная сумма
    result = await checker.check_invoice(
        amount=2400.0,
        description="Оплата подписки — Базовый",
        tariff_name="Базовый",
    )
    assert result.passed, f"Ожидалось passed=True, issues: {result.issues}"

    # Непроход: сумма не совпадает с тарифом
    result = await checker.check_invoice(
        amount=5000.0,
        description="Оплата подписки — Базовый",
        tariff_name="Базовый",
    )
    assert not result.passed
    assert any("не совпадает" in i for i in result.issues)

    print("✅ test_safety_checker passed")


async def test_approval_manager():
    """Проверить менеджер согласования."""
    approval = ApprovalManager()

    result = SafetyCheckResult(
        passed=False,
        issues=["Тестовая проблема"],
        requires_approval=True,
    )

    assert approval.needs_approval(result) is True

    action_id = approval.log_action(
        ActionKind.invoice_created,
        "Тестовое действие",
        requires_approval=True,
    )
    approval.approve(action_id, "operator1")
    assert action_id not in approval._pending

    print("✅ test_approval_manager passed")


async def test_config_load():
    """Проверить загрузку конфига."""
    config = load_config(Path(__file__).parent.parent / "config" / "mock.yaml")
    assert config.name == "Тестовый магазин"
    assert config.mcp_mode == "mock"
    assert len(config.catalog) == 3
    assert config.safety.max_single_invoice_amount == 100000.0

    print("✅ test_config_load passed")


async def main():
    await test_mock_mcp()
    await test_safety_checker()
    await test_approval_manager()
    await test_config_load()
    print("\n🎉 All tests passed!")


if __name__ == "__main__":
    asyncio.run(main())
