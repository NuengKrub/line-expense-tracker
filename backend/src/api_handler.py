"""AWS Lambda handler for the Web Dashboard REST API (/api/*).

Endpoints:
  - GET    /api/health
  - GET    /api/transactions?month=YYYY-MM&type=income|expense&category=...&q=...
  - POST   /api/transactions         (manual entry OR {message: "#กาแฟ 65"} LINE syntax)
  - DELETE /api/transactions?sk=...
  - GET    /api/summary?month=YYYY-MM
  - GET    /api/export?month=YYYY-MM (UTF-8 BOM CSV for Excel)
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import unquote

from db import _previous_months, compute_summary, get_repository, now_bangkok
from webhook_handler import process_text_message

MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _cors_headers() -> dict[str, str]:
    origin = os.environ.get("ALLOWED_ORIGIN", "*")
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Headers": "Content-Type,Authorization,X-Api-Key",
        "Access-Control-Allow-Methods": "GET,POST,DELETE,OPTIONS",
    }


def _json_response(status_code: int, payload: Any) -> dict[str, Any]:
    headers = {"Content-Type": "application/json; charset=utf-8", **_cors_headers()}
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _check_auth(event: dict[str, Any]) -> bool:
    expected_pin = os.environ.get("DASHBOARD_PIN", "").strip()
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


def _resolve_month(query: dict[str, Any]) -> str:
    raw = (query.get("month") or "").strip()
    if MONTH_RE.match(raw):
        return raw
    return now_bangkok().strftime("%Y-%m")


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
                "auth_required": bool(os.environ.get("DASHBOARD_PIN", "").strip()),
                "dashboard_url": os.environ.get("DASHBOARD_URL", "https://expense.nuengkrub.com"),
            },
        )

    if not _check_auth(event):
        return _json_response(401, {"error": "Unauthorized: invalid dashboard PIN"})

    repo = get_repository()
    ledger_id = query.get("ledger") or os.environ.get("DEFAULT_LEDGER_ID", "default")

    # GET /api/transactions
    if method == "GET" and path.endswith("/api/transactions"):
        month = _resolve_month(query)
        tx_type = (query.get("type") or "").strip().lower()
        category = (query.get("category") or "").strip()
        search = (query.get("q") or "").strip().lower()

        items = repo.list_by_prefix(ledger_id, month)
        if tx_type in ("income", "expense"):
            items = [x for x in items if x["type"] == tx_type]
        if category:
            items = [x for x in items if x["category"] == category]
        if search:
            items = [
                x
                for x in items
                if search in x["description"].lower()
                or search in x["category"].lower()
                or search in x["raw_text"].lower()
            ]
        return _json_response(200, {"month": month, "count": len(items), "items": items})

    # POST /api/transactions (supports both LINE message simulation and structured entry)
    if method == "POST" and path.endswith("/api/transactions"):
        try:
            body = json.loads(event.get("body") or "{}")
        except json.JSONDecodeError:
            return _json_response(400, {"error": "Invalid JSON"})

        # Mode A: LINE-style message string (e.g. {"message": "#ค่ากาแฟ 75"})
        if isinstance(body.get("message"), str) and body["message"].strip():
            outcome = process_text_message(
                text=body["message"],
                ledger_id=ledger_id,
                user_id="web",
                source="web-line-sim",
            )
            status = 201 if outcome["action"] == "recorded" else 200
            return _json_response(status, outcome)

        # Mode B: Structured manual entry
        tx_type = (body.get("type") or "expense").strip().lower()
        if tx_type not in ("income", "expense"):
            return _json_response(400, {"error": "type must be income or expense"})

        description = (body.get("description") or "").strip()
        category = (body.get("category") or "").strip() or (
            "รายรับอื่นๆ" if tx_type == "income" else "รายจ่ายทั่วไป"
        )
        if not description:
            return _json_response(400, {"error": "description is required"})

        try:
            amount = Decimal(str(body.get("amount", ""))).quantize(Decimal("0.01"))
        except InvalidOperation:
            return _json_response(400, {"error": "amount must be a valid number"})

        if amount <= 0:
            return _json_response(400, {"error": "amount must be greater than 0"})

        created_at = None
        tx_date = (body.get("tx_date") or "").strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", tx_date):
            now_time = now_bangkok().strftime("%H:%M:%S+07:00")
            created_at = f"{tx_date}T{now_time}"

        saved = repo.add_transaction(
            ledger_id=ledger_id,
            tx_type=tx_type,
            category=category,
            description=description,
            amount=amount,
            raw_text=body.get("raw_text") or f"#{description} {amount}",
            source="web",
            user_id="web",
            created_at=created_at,
        )
        return _json_response(201, {"action": "recorded", "transaction": saved})

    # DELETE /api/transactions?sk=...
    if method == "DELETE" and "/api/transactions" in path:
        sk = unquote(query.get("sk") or "").strip()
        if not sk:
            # Also support /api/transactions/<encoded_sk>
            marker = "/api/transactions/"
            if marker in path:
                sk = unquote(path.split(marker, 1)[1]).strip()
        if not sk:
            return _json_response(400, {"error": "sk parameter is required"})
        deleted = repo.delete_transaction(ledger_id, sk)
        if not deleted:
            return _json_response(404, {"error": "Transaction not found"})
        return _json_response(200, {"deleted": deleted})

    # GET /api/summary
    if method == "GET" and path.endswith("/api/summary"):
        month = _resolve_month(query)
        months_window = _previous_months(month, 6)
        trend_items = repo.list_range(ledger_id, months_window[0], months_window[-1])
        month_items = [x for x in trend_items if x["month"] == month]
        summary = compute_summary(month_items, trend_items, month)
        return _json_response(200, summary)

    # GET /api/export (CSV with UTF-8 BOM for Thai Excel compatibility)
    if method == "GET" and path.endswith("/api/export"):
        month = _resolve_month(query)
        items = repo.list_by_prefix(ledger_id, month)
        buf = io.StringIO()
        buf.write("\ufeff")  # UTF-8 BOM
        writer = csv.writer(buf)
        writer.writerow(["วันที่", "เวลา", "ประเภท", "หมวดหมู่", "รายการ", "จำนวนเงิน (บาท)", "ข้อความดิบ", "แหล่งที่มา"])
        for item in items:
            tx_label = "รายรับ" if item["type"] == "income" else "รายจ่าย"
            time_part = item["created_at"][11:19] if len(item["created_at"]) >= 19 else ""
            writer.writerow(
                [
                    item["tx_date"],
                    time_part,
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
                "Content-Disposition": f'attachment; filename="expenses-{month}.csv"',
                **_cors_headers(),
            },
            "body": buf.getvalue(),
        }

    return _json_response(404, {"error": f"Route not found: {method} {path}"})
