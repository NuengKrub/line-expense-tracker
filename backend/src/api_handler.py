"""AWS Lambda handler for the Web Dashboard REST API (/api/*).

Endpoints:
  - GET    /api/health
  - GET    /api/me
  - GET    /api/settings                     (per-user budgets, custom categories & rules)
  - PUT    /api/settings                     (save per-user budgets, custom categories & rules)
  - GET    /api/transactions?month=YYYY-MM&type=...&category=...&bank=...&q=...
  - POST   /api/transactions                 (manual entry OR single/multi-line LINE syntax)
  - PUT    /api/transactions                 (edit existing transaction by sk)
  - DELETE /api/transactions?sk=...
  - GET    /api/daily?date=YYYY-MM-DD        (daily KPIs, breakdowns & itemized transactions)
  - GET    /api/summary?month=YYYY-MM        (KPIs, charts, bank breakdown, budget_status)
  - GET    /api/yearly?year=YYYY             (12-month yearly summary)
  - GET    /api/export?date=YYYY-MM-DD|month=YYYY-MM|year=YYYY (UTF-8 BOM CSV for Excel)
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import unquote

from config import get_setting, get_signing_secret, verify_ledger_signature
from db import (
    _previous_months,
    compute_budget_status,
    compute_daily_summary,
    compute_summary,
    compute_yearly_summary,
    get_repository,
    now_bangkok,
)
from webhook_handler import process_text_message

logger = logging.getLogger(__name__)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
YEAR_RE = re.compile(r"^\d{4}$")


def _cors_headers() -> dict[str, str]:
    origin = os.environ.get("ALLOWED_ORIGIN", "*")
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Headers": "Content-Type,Authorization,X-Api-Key,X-Ledger-Id,X-Ledger-Sig",
        "Access-Control-Allow-Methods": "GET,POST,PUT,DELETE,OPTIONS",
    }


def _json_response(status_code: int, payload: Any) -> dict[str, Any]:
    headers = {"Content-Type": "application/json; charset=utf-8", **_cors_headers()}
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _check_pin(event: dict[str, Any]) -> bool:
    expected_pin = get_setting("DASHBOARD_PIN")
    if not expected_pin:
        return True
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    query = event.get("queryStringParameters") or {}
    provided = (
        headers.get("x-api-key")
        or headers.get("authorization", "").removeprefix("Bearer ").strip()
        or query.get("token", "")
    )
    return provided == expected_pin


def _resolve_authorized_ledger(
    event: dict[str, Any],
    body: dict[str, Any] | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Validate per-user (ledger, sig) credentials and return (ledger_id, error_response)."""
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    query = event.get("queryStringParameters") or {}
    payload = body or {}

    ledger_id = (
        headers.get("x-ledger-id")
        or query.get("ledger")
        or str(payload.get("ledger") or "")
    ).strip()
    sig = (
        headers.get("x-ledger-sig")
        or query.get("sig")
        or str(payload.get("sig") or "")
    ).strip()

    signing_secret = get_signing_secret()
    is_local_dev = os.environ.get("USE_SQLITE") == "1" and not get_setting("LINE_CHANNEL_SECRET")

    if signing_secret and not is_local_dev:
        if not ledger_id or not verify_ledger_signature(ledger_id, sig):
            reason = (
                "missing_ledger"
                if not ledger_id
                else ("missing_sig" if not sig else "sig_mismatch")
            )
            logger.warning(
                "Ledger auth rejected: reason=%s has_ledger=%s has_sig=%s sig_len=%d",
                reason,
                bool(ledger_id),
                bool(sig),
                len(sig),
            )
            return None, _json_response(
                403,
                {
                    "error": "กรุณาเปิดหน้านี้จากปุ่ม 'เปิดตาราง/กราฟ' ในแชท LINE บอท N-save ของคุณเท่านั้น",
                    "code": "LEDGER_SIG_REQUIRED",
                    "reason": reason,
                },
            )
        return ledger_id, None

    if ledger_id and sig and not verify_ledger_signature(ledger_id, sig):
        return None, _json_response(
            403,
            {"error": "Invalid ledger signature", "code": "LEDGER_SIG_REQUIRED", "reason": "sig_mismatch"},
        )
    return ledger_id or os.environ.get("DEFAULT_LEDGER_ID", "default"), None


def _resolve_date(query: dict[str, Any]) -> str:
    raw = (query.get("date") or "").strip()
    if DATE_RE.match(raw):
        yr = int(raw[:4])
        if yr >= 2400:
            raw = f"{yr - 543}{raw[4:]}"
        try:
            datetime.strptime(raw, "%Y-%m-%d")
            return raw
        except ValueError:
            pass
    return now_bangkok().strftime("%Y-%m-%d")


def _resolve_month(query: dict[str, Any]) -> str:
    raw = (query.get("month") or "").strip()
    if MONTH_RE.match(raw):
        return raw
    return now_bangkok().strftime("%Y-%m")


def _resolve_year(query: dict[str, Any]) -> str:
    raw = (query.get("year") or "").strip()
    if YEAR_RE.match(raw):
        yr = int(raw)
        return str(yr - 543) if yr >= 2400 else raw
    return now_bangkok().strftime("%Y")


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    http_ctx = (event.get("requestContext") or {}).get("http") or {}
    method = (http_ctx.get("method") or event.get("httpMethod") or "GET").upper()
    path = http_ctx.get("path") or event.get("rawPath") or event.get("path") or "/"
    query = event.get("queryStringParameters") or {}

    if method == "OPTIONS":
        return {"statusCode": 204, "headers": _cors_headers(), "body": ""}

    if path.endswith("/api/health"):
        return _json_response(
            200,
            {
                "status": "ok",
                "auth_required": bool(get_setting("DASHBOARD_PIN")),
                "private_mode": True,
                "dashboard_url": get_setting("DASHBOARD_URL", "https://expense.nuengkrub.com"),
            },
        )

    if not _check_pin(event):
        return _json_response(401, {"error": "Unauthorized: invalid dashboard PIN"})

    body_dict: dict[str, Any] | None = None
    if method in ("POST", "PUT"):
        try:
            body_dict = json.loads(event.get("body") or "{}")
            if not isinstance(body_dict, dict):
                return _json_response(400, {"error": "Invalid JSON object"})
        except json.JSONDecodeError:
            return _json_response(400, {"error": "Invalid JSON"})

    if path.endswith("/api/ledgers"):
        return _json_response(403, {"error": "Ledger listing is disabled for privacy"})

    ledger_id, auth_err = _resolve_authorized_ledger(event, body_dict)
    if auth_err is not None or not ledger_id:
        return auth_err or _json_response(403, {"error": "Forbidden"})

    repo = get_repository()

    # GET /api/me
    if method == "GET" and path.endswith("/api/me"):
        profile = repo.get_ledger(ledger_id)
        return _json_response(200, profile)

    # GET /api/settings
    if method == "GET" and path.endswith("/api/settings"):
        settings = repo.get_user_settings(ledger_id)
        return _json_response(200, settings)

    # PUT /api/settings
    if method == "PUT" and path.endswith("/api/settings"):
        assert body_dict is not None
        saved = repo.save_user_settings(ledger_id, body_dict)
        return _json_response(200, saved)

    # GET /api/transactions
    if method == "GET" and path.endswith("/api/transactions"):
        month = _resolve_month(query)
        tx_type = (query.get("type") or "").strip().lower()
        category = (query.get("category") or "").strip()
        bank = (query.get("bank") or "").strip()
        search = (query.get("q") or "").strip().lower()

        items = repo.list_by_prefix(ledger_id, month)
        if tx_type in ("income", "expense"):
            items = [x for x in items if x["type"] == tx_type]
        if category:
            items = [x for x in items if x["category"] == category]
        if bank:
            if bank == "ไม่ระบุธนาคาร":
                items = [x for x in items if not (x.get("bank") or "").strip()]
            else:
                items = [x for x in items if (x.get("bank") or "").strip() == bank]
        if search:
            items = [
                x
                for x in items
                if search in x["description"].lower()
                or search in x["category"].lower()
                or search in (x.get("bank") or "").lower()
                or search in x["raw_text"].lower()
            ]
        return _json_response(200, {"ledger": ledger_id, "month": month, "count": len(items), "items": items})

    # POST /api/transactions
    if method == "POST" and path.endswith("/api/transactions"):
        assert body_dict is not None
        profile = repo.get_ledger(ledger_id)
        owner_name = (body_dict.get("user_name") or "").strip() or profile.get("display_name", "")

        if isinstance(body_dict.get("message"), str) and body_dict["message"].strip():
            outcome = process_text_message(
                text=body_dict["message"],
                ledger_id=ledger_id,
                user_id=ledger_id if ledger_id != "default" else "web",
                user_name=owner_name,
                source="web-line-sim",
                is_group=False,
                require_prefix=False,
            )
            status = 201 if outcome["action"] == "recorded" else 200
            return _json_response(status, outcome)

        tx_type = (body_dict.get("type") or "expense").strip().lower()
        if tx_type not in ("income", "expense"):
            return _json_response(400, {"error": "type must be income or expense"})

        description = (body_dict.get("description") or "").strip()
        category = (body_dict.get("category") or "").strip() or (
            "รายรับอื่นๆ" if tx_type == "income" else "รายจ่ายทั่วไป"
        )
        bank = (body_dict.get("bank") or "").strip()
        if not description:
            return _json_response(400, {"error": "description is required"})

        try:
            amount = Decimal(str(body_dict.get("amount", ""))).quantize(Decimal("0.01"))
        except InvalidOperation:
            return _json_response(400, {"error": "amount must be a valid number"})

        if amount <= 0:
            return _json_response(400, {"error": "amount must be greater than 0"})

        created_at = None
        tx_date = (body_dict.get("tx_date") or "").strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", tx_date):
            now_time = now_bangkok().strftime("%H:%M:%S+07:00")
            created_at = f"{tx_date}T{now_time}"

        saved = repo.add_transaction(
            ledger_id=ledger_id,
            tx_type=tx_type,
            category=category,
            bank=bank,
            description=description,
            amount=amount,
            raw_text=body_dict.get("raw_text") or f"{description} {amount}",
            source="web",
            user_id=ledger_id if ledger_id != "default" else "web",
            user_name=owner_name,
            created_at=created_at,
        )
        return _json_response(201, {"action": "recorded", "transaction": saved})

    # PUT /api/transactions (Edit existing transaction)
    if method == "PUT" and "/api/transactions" in path:
        assert body_dict is not None
        sk = (body_dict.get("sk") or unquote(query.get("sk") or "")).strip()
        if not sk:
            return _json_response(400, {"error": "sk is required"})

        tx_type = (body_dict.get("type") or "expense").strip().lower()
        if tx_type not in ("income", "expense"):
            return _json_response(400, {"error": "type must be income or expense"})

        description = (body_dict.get("description") or "").strip()
        category = (body_dict.get("category") or "").strip() or (
            "รายรับอื่นๆ" if tx_type == "income" else "รายจ่ายทั่วไป"
        )
        bank = (body_dict.get("bank") or "").strip()
        tx_date = (body_dict.get("tx_date") or "").strip()
        if not description:
            return _json_response(400, {"error": "description is required"})
        if tx_date and not re.match(r"^\d{4}-\d{2}-\d{2}$", tx_date):
            return _json_response(400, {"error": "tx_date must be YYYY-MM-DD"})

        try:
            amount = Decimal(str(body_dict.get("amount", ""))).quantize(Decimal("0.01"))
        except InvalidOperation:
            return _json_response(400, {"error": "amount must be a valid number"})

        if amount <= 0:
            return _json_response(400, {"error": "amount must be greater than 0"})

        updated = repo.update_transaction(
            ledger_id,
            sk,
            tx_type=tx_type,
            category=category,
            bank=bank,
            description=description,
            amount=amount,
            tx_date=tx_date or None,
        )
        if not updated:
            return _json_response(404, {"error": "Transaction not found"})
        return _json_response(200, {"action": "updated", "transaction": updated})

    # DELETE /api/transactions?sk=...
    if method == "DELETE" and "/api/transactions" in path:
        sk = unquote(query.get("sk") or "").strip()
        if not sk:
            marker = "/api/transactions/"
            if marker in path:
                sk = unquote(path.split(marker, 1)[1]).strip()
        if not sk:
            return _json_response(400, {"error": "sk parameter is required"})
        deleted = repo.delete_transaction(ledger_id, sk)
        if not deleted:
            return _json_response(404, {"error": "Transaction not found"})
        return _json_response(200, {"deleted": deleted})

    # GET /api/daily?date=YYYY-MM-DD
    if method == "GET" and path.endswith("/api/daily"):
        date_str = _resolve_date(query)
        day_items = repo.list_by_prefix(ledger_id, date_str)
        daily = compute_daily_summary(day_items, date_str)
        daily["ledger"] = ledger_id
        return _json_response(200, daily)

    # GET /api/summary
    if method == "GET" and path.endswith("/api/summary"):
        month = _resolve_month(query)
        months_window = _previous_months(month, 6)
        trend_items = repo.list_range(ledger_id, months_window[0], months_window[-1])
        month_items = [x for x in trend_items if x["month"] == month]
        summary = compute_summary(month_items, trend_items, month)
        settings = repo.get_user_settings(ledger_id)
        summary["ledger"] = ledger_id
        summary["budget_status"] = compute_budget_status(summary, settings.get("budgets"))
        summary["settings"] = settings
        return _json_response(200, summary)

    # GET /api/yearly?year=YYYY
    if method == "GET" and path.endswith("/api/yearly"):
        year = _resolve_year(query)
        year_items = repo.list_range(ledger_id, f"{year}-01", f"{year}-12")
        yearly = compute_yearly_summary(year_items, year)
        yearly["ledger"] = ledger_id
        return _json_response(200, yearly)

    # GET /api/export (supports date=YYYY-MM-DD, month=YYYY-MM, OR year=YYYY)
    if method == "GET" and path.endswith("/api/export"):
        raw_date = (query.get("date") or "").strip()
        raw_year = (query.get("year") or "").strip()
        if raw_date and DATE_RE.match(raw_date):
            date_str = _resolve_date(query)
            items = repo.list_by_prefix(ledger_id, date_str)
            filename = f"expenses-day-{date_str}.csv"
        elif raw_year and YEAR_RE.match(raw_year):
            year = _resolve_year(query)
            items = repo.list_range(ledger_id, f"{year}-01", f"{year}-12")
            filename = f"expenses-year-{year}.csv"
        else:
            month = _resolve_month(query)
            items = repo.list_by_prefix(ledger_id, month)
            filename = f"expenses-{month}.csv"

        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow(["วันที่", "เวลา", "ผู้บันทึก", "ธนาคาร", "ประเภท", "หมวดหมู่", "รายการ", "จำนวนเงิน (บาท)", "ข้อความดิบ", "แหล่งที่มา"])
        for item in items:
            tx_label = "รายรับ" if item["type"] == "income" else "รายจ่าย"
            time_part = item["created_at"][11:19] if len(item["created_at"]) >= 19 else ""
            writer.writerow(
                [
                    item["tx_date"],
                    time_part,
                    item.get("user_name") or item.get("user_id") or "",
                    item.get("bank") or "",
                    tx_label,
                    item["category"],
                    item["description"],
                    f"{item['amount']:.2f}",
                    item["raw_text"],
                    item["source"],
                ]
            )
        return {
            "statusCode": 200,
            "headers": {
                "Content-Type": "text/csv; charset=utf-8",
                "Content-Disposition": f'attachment; filename="{filename}"',
                **_cors_headers(),
            },
            "body": buf.getvalue(),
        }

    return _json_response(404, {"error": f"Route not found: {method} {path}"})
