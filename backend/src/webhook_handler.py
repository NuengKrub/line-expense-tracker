"""AWS Lambda handler for LINE Messaging API Webhook (POST /webhook)."""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any

from db import compute_summary, get_repository, now_bangkok
from line_client import reply_text, verify_signature
from parser import ParsedCommand, ParsedTransaction, format_currency, parse_message

MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _get_ledger_id(event_source: dict[str, Any]) -> str:
    """Resolve ledger partition key.

    By default uses a shared ledger ("default") so personal chat / family group
    and the web dashboard at https://expense.nuengkrub.com view the same ledger.
    Set SEPARATE_LEDGERS=1 to isolate each LINE user/group.
    """
    if os.environ.get("SEPARATE_LEDGERS") != "1":
        return os.environ.get("DEFAULT_LEDGER_ID", "default")
    return (
        event_source.get("groupId")
        or event_source.get("roomId")
        or event_source.get("userId")
        or "default"
    )


def _format_help(dashboard_url: str) -> str:
    lines = [
        "วิธีบันทึก รายรับ-รายจ่าย",
        "ขึ้นต้นข้อความด้วย # ตามด้วยรายการและจำนวนเงิน",
        "",
        "ตัวอย่างรายรับ:",
        "• #เงินเดือน 45000",
        "• #เงินเก็บ 5000",
        "• +ขายของ 800 (บังคับเป็นรายรับ)",
        "",
        "ตัวอย่างรายจ่าย:",
        "• #ค่าเตี๋ยว 60",
        "• #ข้าวเช้า 55",
        "• #กาแฟ 75",
        "• #เค็ก 120",
        "• #ค่าทางด่วน 50",
        "• #ให้เงินลูก 200",
        "",
        "คำสั่งอื่นๆ:",
        "• #สรุปวันนี้ — ยอดวันนี้",
        "• #สรุป — ยอดเดือนนี้",
        "• #ลบ — ยกเลิกรายการล่าสุด",
        f"• #กราฟ — เปิดเว็บตารางและกราฟ ({dashboard_url})",
    ]
    return "\n".join(lines)


def process_text_message(
    *,
    text: str,
    ledger_id: str = "default",
    user_id: str = "",
    source: str = "line",
) -> dict[str, Any]:
    """Core text processing logic shared between LINE webhook and web simulator."""
    repo = get_repository()
    dashboard_url = os.environ.get("DASHBOARD_URL", "https://expense.nuengkrub.com")
    parsed = parse_message(text)

    if parsed is None:
        return {"action": "ignored", "reply": None}

    today_str = now_bangkok().strftime("%Y-%m-%d")
    month_str = today_str[:7]

    if isinstance(parsed, ParsedCommand):
        if parsed.command == "help":
            return {"action": "command", "command": "help", "reply": _format_help(dashboard_url)}

        if parsed.command == "web":
            return {
                "action": "command",
                "command": "web",
                "reply": f"ดูตารางและกราฟรายรับ-รายจ่ายได้ที่:\n{dashboard_url}",
            }

        if parsed.command == "undo":
            deleted = repo.delete_latest(ledger_id)
            if not deleted:
                return {"action": "command", "command": "undo", "reply": "ยังไม่มีรายการให้ลบครับ"}
            label = "รายรับ" if deleted["type"] == "income" else "รายจ่าย"
            return {
                "action": "command",
                "command": "undo",
                "deleted": deleted,
                "reply": (
                    f"ลบรายการล่าสุดแล้ว:\n"
                    f"• {label}: {deleted['description']} {format_currency(deleted['amount'])} บาท"
                ),
            }

        if parsed.command == "summary_today":
            items = repo.list_by_prefix(ledger_id, today_str)
            inc = sum(x["amount"] for x in items if x["type"] == "income")
            exp = sum(x["amount"] for x in items if x["type"] == "expense")
            net = inc - exp
            reply = (
                f"สรุปยอดวันนี้ ({today_str})\n"
                f"• รายรับ: +{format_currency(inc)} บาท\n"
                f"• รายจ่าย: -{format_currency(exp)} บาท\n"
                f"• คงเหลือ: {format_currency(net)} บาท ({len(items)} รายการ)"
            )
            return {"action": "command", "command": "summary_today", "reply": reply}

        if parsed.command == "summary_month":
            target_month = parsed.argument if MONTH_RE.match(parsed.argument) else month_str
            month_items = repo.list_by_prefix(ledger_id, target_month)
            summary = compute_summary(month_items, month_items, target_month)
            top_cats = summary["expense_categories"][:3]
            top_lines = [
                f"  - {c['category']}: {format_currency(c['total'])} บาท ({c['pct']}%)"
                for c in top_cats
            ]
            lines = [
                f"สรุปยอดเดือน {target_month}",
                f"• รายรับรวม: +{format_currency(summary['total_income'])} บาท",
                f"• รายจ่ายรวม: -{format_currency(summary['total_expense'])} บาท",
                f"• คงเหลือสุทธิ: {format_currency(summary['net_balance'])} บาท",
            ]
            if top_lines:
                lines.append("หมวดรายจ่ายสูงสุด:")
                lines.extend(top_lines)
            lines.append(f"ดูกราฟทั้งหมด: {dashboard_url}")
            return {"action": "command", "command": "summary_month", "reply": "\n".join(lines)}

    if isinstance(parsed, ParsedTransaction):
        saved = repo.add_transaction(
            ledger_id=ledger_id,
            tx_type=parsed.tx_type,
            category=parsed.category,
            description=parsed.description,
            amount=parsed.amount,
            raw_text=parsed.raw_text,
            source=source,
            user_id=user_id,
        )
        today_items = repo.list_by_prefix(ledger_id, today_str)
        today_expense = sum(x["amount"] for x in today_items if x["type"] == "expense")
        today_income = sum(x["amount"] for x in today_items if x["type"] == "income")

        if parsed.tx_type == "income":
            reply = (
                f"✅ บันทึกรายรับแล้ว\n"
                f"• {parsed.description}: +{format_currency(parsed.amount)} บาท\n"
                f"• หมวด: {parsed.category}\n"
                f"รายรับวันนี้รวม: +{format_currency(today_income)} บาท"
            )
        else:
            reply = (
                f"✅ บันทึกรายจ่ายแล้ว\n"
                f"• {parsed.description}: -{format_currency(parsed.amount)} บาท\n"
                f"• หมวด: {parsed.category}\n"
                f"รายจ่ายวันนี้รวม: -{format_currency(today_expense)} บาท"
            )
        return {"action": "recorded", "transaction": saved, "reply": reply}

    return {"action": "ignored", "reply": None}


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """AWS Lambda entrypoint for API Gateway HTTP API v2."""
    raw_body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body_bytes = base64.b64decode(raw_body)
    else:
        body_bytes = raw_body.encode("utf-8")

    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    signature = headers.get("x-line-signature", "")
    channel_secret = os.environ.get("LINE_CHANNEL_SECRET", "")
    channel_access_token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")

    if channel_secret and not verify_signature(body_bytes, signature, channel_secret):
        return {
            "statusCode": 401,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Invalid LINE signature"}),
        }

    try:
        payload = json.loads(body_bytes.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Invalid JSON body"}),
        }

    results = []
    for line_event in payload.get("events", []):
        if line_event.get("type") != "message":
            continue
        message = line_event.get("message") or {}
        if message.get("type") != "text":
            continue

        text = message.get("text", "")
        source_info = line_event.get("source") or {}
        ledger_id = _get_ledger_id(source_info)
        user_id = source_info.get("userId", "")

        outcome = process_text_message(
            text=text,
            ledger_id=ledger_id,
            user_id=user_id,
            source="line",
        )
        results.append(outcome)

        reply_token = line_event.get("replyToken", "")
        if outcome.get("reply") and reply_token and channel_access_token:
            reply_text(reply_token, outcome["reply"], channel_access_token)

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"ok": True, "processed": len(results)}, ensure_ascii=False),
    }
