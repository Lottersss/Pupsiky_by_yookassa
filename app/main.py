"""FastAPI-приложение «Оплачено?»."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from app.agent.detective import DetectiveAgent
from app.agent.renewals import RenewalsAgent
from app.config import ClientConfig, load_config
from app.database import init_db
from app.mcp.adapter import MCPAdapter, create_mcp_adapter
from app.models import (
    CreateInvoiceRequest,
    DetectiveQuery,
    DetectiveResponse,
    SafetyCheckResult,
)
from app.safety.approval import ApprovalManager
from app.safety.checker import SafetyChecker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

config: ClientConfig
mcp: MCPAdapter
detective: DetectiveAgent
renewals: RenewalsAgent
safety: SafetyChecker
approval: ApprovalManager
scheduler: AsyncIOScheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()

    global config, mcp, detective, renewals, safety, approval, scheduler

    config_path = Path(__file__).parent.parent / "config" / "mock.yaml"
    config = load_config(config_path)

    mcp = create_mcp_adapter(config.mcp_mode, config.token, config.subaccount_id)
    safety = SafetyChecker(config)
    approval = ApprovalManager()

    detective = DetectiveAgent(mcp, config)
    renewals = RenewalsAgent(mcp, config, safety, approval)

    scheduler = AsyncIOScheduler()
    if config.scheduler.enabled:
        scheduler.add_job(
            renewals.process_due_subscriptions,
            "interval",
            seconds=config.scheduler.check_interval_seconds,
            id="renewals_check",
        )
    scheduler.start()

    logger.info("Оплачено? запущен в режиме %s", config.mcp_mode)
    yield

    scheduler.shutdown()


app = FastAPI(
    title="Оплачено? — ИИ-оператор платёжных обращений",
    version="0.1.0",
    lifespan=lifespan,
)

WEB_DIR = Path(__file__).parent / "web"


@app.get("/", response_class=HTMLResponse)
async def web_console():
    return (WEB_DIR / "console.html").read_text(encoding="utf-8")


@app.get("/static/{path:path}")
async def static_files(path: str):
    file_path = WEB_DIR / path
    if file_path.exists():
        return FileResponse(file_path)
    raise HTTPException(status_code=404, detail="Not found")


@app.post("/api/detective", response_model=DetectiveResponse)
async def detective_query(req: DetectiveQuery):
    result = await detective.investigate(req.query, req.client_name)
    return result


@app.post("/api/safety/invoice", response_model=SafetyCheckResult)
async def safety_check_invoice(req: CreateInvoiceRequest):
    result = await safety.check_invoice(
        amount=req.amount,
        description=req.description,
        tariff_name=req.tariff_name,
    )
    return result


@app.post("/api/approve/{action_id}")
async def approve_action(
    action_id: str,
    operator: str = Query(..., description="Имя оператора"),
):
    approval.approve(action_id, operator)
    return {"status": "approved", "action_id": action_id}


@app.post("/api/reject/{action_id}")
async def reject_action(
    action_id: str,
    operator: str = Query(...),
    reason: str = Query("", description="Причина отклонения"),
):
    approval.reject(action_id, operator, reason)
    return {"status": "rejected", "action_id": action_id}


@app.post("/api/renewals/process")
async def process_renewals():
    result = await renewals.process_due_subscriptions()
    return result


@app.post("/api/renewals/remind/{invoice_id}")
async def send_remind(invoice_id: str, tone: str = "polite"):
    result = await renewals.send_reminder(invoice_id, tone)
    return result


@app.post("/api/renewals/retry/{payment_id}")
async def retry_payment(payment_id: str):
    result = await renewals.handle_payment_failure(payment_id)
    return result


@app.get("/health")
async def health():
    return {"status": "ok", "mode": config.mcp_mode}
