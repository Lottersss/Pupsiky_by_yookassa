"""Pydantic-модели для API."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# ── Enums ──────────────────────────────────────────────────────────

class InvoiceStatus(str, Enum):
    pending = "pending"
    paid = "paid"
    cancelled = "cancelled"
    expired = "expired"


class ReminderTone(str, Enum):
    polite = "polite"
    firm = "firm"
    urgent = "urgent"


class ActionKind(str, Enum):
    invoice_created = "invoice_created"
    reminder_sent = "reminder_sent"
    payment_found = "payment_found"
    refund_requested = "refund_requested"
    mass_mail = "mass_mail"
    discount_applied = "discount_applied"
    debt_written_off = "debt_written_off"


# ── Request models ─────────────────────────────────────────────────

class DetectiveQuery(BaseModel):
    """Запрос модуля «Детектив»: клиент пишет, почему нет доступа."""

    query: str = Field(..., description="Свободный текст обращения клиента")
    client_name: str = Field(..., description="Имя/логин клиента")


class CreateInvoiceRequest(BaseModel):
    """Ручное создание счёта через веб-консоль."""

    client_name: str
    amount: float
    description: str
    tariff_name: Optional[str] = None


# ── Response models ────────────────────────────────────────────────

class PaymentMatch(BaseModel):
    """Результат поиска платежа детективом."""

    payment_id: str | None = None
    amount: float | None = None
    status: str | None = None
    created_at: str | None = None
    description: str | None = None
    diagnosis: str = Field(..., description="Причина простыми словами")
    suggested_action: str | None = None


class InvoiceDetail(BaseModel):
    """Детали счёта."""

    id: int
    yookassa_invoice_id: str
    client_name: str
    amount: float
    status: InvoiceStatus
    created_at: str
    updated_at: str


class ReminderLog(BaseModel):
    """Запись о напоминании."""

    id: int
    invoice_id: int
    sent_at: str
    tone: ReminderTone


class ActionEntry(BaseModel):
    """Запись в журнале действий."""

    id: int
    timestamp: str
    action: ActionKind
    details: str | None
    requires_approval: bool


class DetectiveResponse(BaseModel):
    """Ответ детектива."""

    found: bool
    matches: list[PaymentMatch]
    diagnosis: str
    suggested_action: str | None = None


class SafetyCheckResult(BaseModel):
    """Результат проверки safety-слоем."""

    passed: bool
    issues: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    approved_by: str | None = None
