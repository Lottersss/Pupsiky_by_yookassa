"""Конфигурация приложения: YAML-файл клиента + переменные окружения."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class LLMConfig(BaseModel):
    """Параметры вызова языковой модели."""

    model: str = "GigaChat"
    api_key: str = ""
    credentials: str = ""
    verify_ssl_certs: bool = True
    system_prompt: str = ""


class SafetyConfig(BaseModel):
    """Пороги safety-слоя."""

    max_single_invoice_amount: float = 100_000.0
    max_daily_reminders_per_client: int = 3
    quiet_hours_start: str = "22:00"
    quiet_hours_end: str = "08:00"
    require_approval_above: float = 50_000.0


class SchedulerConfig(BaseModel):
    """Параметры планировщика напоминаний."""

    enabled: bool = True
    check_interval_seconds: int = 300
    reminder_template: str = (
        "Напоминаем, что у вас неоплаченный счёт. "
        "Перейдите по ссылке для оплаты: {payment_link}"
    )


class ClientConfig(BaseModel):
    """Полный конфиг одного магазина."""

    name: str
    token: str
    subaccount_id: str | None = None
    catalog: list[dict[str, Any]] = Field(default_factory=list)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    mcp_mode: str = "mock"  # mock | production


def load_config(path: str | Path) -> ClientConfig:
    """Загрузить и валидировать YAML-конфиг."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ClientConfig(**data)
