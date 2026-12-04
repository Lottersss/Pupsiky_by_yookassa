"""SQLite-движок и таблицы."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "opladeno.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = _get_conn()
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                yookassa_invoice_id TEXT UNIQUE,
                client_name TEXT NOT NULL,
                amount REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL,
                sent_at TEXT NOT NULL,
                tone TEXT NOT NULL DEFAULT 'polite',
                FOREIGN KEY (invoice_id) REFERENCES invoices(id)
            );

            CREATE TABLE IF NOT EXISTS action_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT,
                requires_approval INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_name TEXT NOT NULL,
                tariff_name TEXT NOT NULL,
                amount REAL NOT NULL,
                next_due_date TEXT,
                status TEXT NOT NULL DEFAULT 'active'
            );

            INSERT OR IGNORE INTO subscriptions (client_name, tariff_name, amount, next_due_date, status)
            VALUES
                ('Анна', 'Базовый', 2400.0, datetime('now', '-1 day'), 'active'),
                ('Борис', 'Продвинутый', 4900.0, datetime('now', '-2 hours'), 'active'),
                ('Виктория', 'Базовый', 2400.0, datetime('now', '-3 days'), 'active');
        """)
        conn.commit()
    finally:
        conn.close()


def get_due_subscriptions() -> list[dict[str, Any]]:
    conn = _get_conn()
    try:
        now = datetime.now().isoformat()
        rows = conn.execute(
            "SELECT * FROM subscriptions WHERE status = 'active' AND next_due_date <= ? ORDER BY next_due_date",
            (now,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_reminders_count_for_client(client_name: str) -> int:
    conn = _get_conn()
    try:
        cutoff = (datetime.now() - timedelta(days=30)).isoformat()
        rows = conn.execute(
            """SELECT COUNT(*) as cnt FROM reminders r
               JOIN invoices i ON r.invoice_id = i.id
               WHERE i.client_name = ? AND r.sent_at >= ?""",
            (client_name, cutoff),
        ).fetchone()
        return rows["cnt"] if rows else 0
    finally:
        conn.close()


def log_action(action: str, details: str, requires_approval: bool = False) -> int:
    conn = _get_conn()
    try:
        ts = datetime.now().isoformat()
        cur = conn.execute(
            "INSERT INTO action_log (timestamp, action, details, requires_approval) VALUES (?, ?, ?, ?)",
            (ts, action, details, 1 if requires_approval else 0),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def log_reminder(invoice_id: int, tone: str) -> int:
    conn = _get_conn()
    try:
        ts = datetime.now().isoformat()
        cur = conn.execute(
            "INSERT INTO reminders (invoice_id, sent_at, tone) VALUES (?, ?, ?)",
            (invoice_id, ts, tone),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()
