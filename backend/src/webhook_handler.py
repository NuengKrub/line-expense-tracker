"""AWS Lambda handler for LINE Messaging API Webhook (POST /webhook).

Behavior:
  - 1-on-1 personal chat with the bot: works WITHOUT prefix (e.g. "ค่าขนม 50", "เงินเดือน 45000")
    as well as with prefix ("#ค่าขนม 50", "+ขายของ 800").
  - Group / Room chat: REQUIRES prefix (#, ., /, +, -) so regular chat messages are ignored.
  - Per-user isolation: every user's transactions are stored under their own LINE userId ledger
    so multiple members in a group chat never mix their data together.
  - Quick Reply menu buttons attached to every bot response for 1-tap actions in LINE.
"""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any
from urllib.parse import quote

from config import get_setting
from db import compute_summary, get_repository, now_bangkok
from line_client import (
    build_quick_reply_items,
    get_user_display_name,
    reply_text,
    verify_signature,
)
from parser import ParsedCommand, ParsedTransaction, format_currency, parse_message

MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _resolve_ledger_id(event_source: dict[str, Any]) -> str:
    """Isolate every person's ledger by LINE userId (even inside group chats)."""
    if os.environ.get("SHARED_SINGLE_LEDGER") == "1":
        return os.environ.get("DEFAULT_LEDGER_ID", "default")
    return (
        event_source.get("userId")
        or event_source.get("groupId")
        or event_source.get("roomId")
        or os.environ.get("DEFAULT_LEDGER_ID", "default")
    )


def _build_dashboard_link(ledger_id: str) -> str:
    base = get_setting("DASHBOARD_URL", "https://expense.nuengkrub.com").rstrip("/")
    if ledger_id and ledger_id != "default":
        return f"{base}/?ledger={quote(ledger_id)}"
    return base


def _format_help(dashboard_url: str, *, is_group: bool) -> str:
    p = "#" if is_group else ""
    mode_note = (
        "ในกลุ่มแชทให้ขึ้นต้นด้วย # (หรือ . / + -) เพื่อแยกจากข้อความคุยทั่วไป\nข้อมูลของแต่ละคนจะแยกเก็บเป็นของใครของมันไม่ปนกันครับ"
        if is_group
        else "ในแชทส่วนตัวพิมพ์รายการ + จำนวนเงินได้เลย ไม่ต้องใส่ # (หรือจะใส่ # / + / - ก็ได้)"
    )
    lines = [
        "วิธีบันทึก รายรับ-รายจ่าย",
        mode_note,
        "",
        "ตัวอย่างรายรับ:",
        f"• {p}เงินเดือน 45000",
        f"• {p}เงินเก็บ 5000",
        "• +ขายของ 800 (บังคับเป็นรายรับ)",
        "",
        "ตัวอย่างรายจ่าย:",
        f"• {p}ค่าขนม 50",
        f"• {p}ค่าน้ำชา 35",
        f"• {p}ค่าเตี๋ยว 60",
        f"• {p}กาแฟ 75",
        f"• {p}ค่าทางด่วน 50",
        f"• {p}ให้เงินลูก 200",
        "",
        "คำสั่งลัด (หรือกดปุ่มด้านล่าง):",
        f"• {p}สรุปวันนี้ — ยอดวันนี้",
        f"• {p}สรุป — ยอดเดือนนี้",
        f"• {p}ลบล่าสุด — ยกเลิกรายการล่าสุด",
        f"• {p}เปิดกราฟ — เปิดตารางและกราฟ ({dashboard_url})",
    ]
    return "\n".join(lines)


def process_text_message(
    *,
    text: str,
    ledger_id: str = "default",
    user_id: str = "",
    user_name: str = "",
    source: str = "line",
    is_group: bool = False,
    require_prefix: bool | None = None,
) -> dict[str, Any]:
    """Core text processing logic shared between LINE webhook and web quick-entry."""
    repo = get_repository()
    dashboard_url = _build_dashboard_link(ledger_id)
    must_have_prefix = is_group if require_prefix is None else require_prefix
    parsed = parse_message(text, require_prefix=must_have_prefix)

    if parsed is None:
        return {"action": "ignored", "reply": None}

    today_str = now_bangkok().strftime("%Y-%m-%d")
    month_str = today_str[:7]
    owner_tag = f" ({user_name})" if user_name else ""

    if isinstance(parsed, ParsedCommand):
        if parsed.command == "help":
            return {
                "action": "command",
                "command": "help",
                "reply": _format_help(dashboard_url, is_group=is_group),
                "dashboard_url": dashboard_url,
            }

        if parsed.command == "web":
            return {
                "action": "command",
                "command": "web",
                "reply": f"เปิดดูตารางและกราฟ{owner_tag}ได้ที่:\n{dashboard_url}",
                "dashboard_url": dashboard_url,
            }

        if parsed.command == "undo":
            deleted = repo.delete_latest(ledger_id)
            if not deleted:
                return {
                    "action": "command",
                    "command": "undo",
                    "reply": f"ยังไม่มีรายการให้ลบครับ{owner_tag}",
                    "dashboard_url": dashboard_url,
                }
            label = "รายรับ" if deleted["type"] == "income" else "รายจ่าย"
            return {
                "action": "command",
                "command": "undo",
                "deleted": deleted,
                "dashboard_url": dashboard_url,
                "reply": (
                    f"ลบรายการล่าสุดแล้ว{owner_tag}:\n"
                    f"• {label}: {deleted['description']} {format_currency(deleted['amount'])} บาท"
                ),
            }

        if parsed.command == "summary_today":
            items = repo.list_by_prefix(ledger_id, today_str)
            inc = sum(x["amount"] for x in items if x["type"] == "income")
            exp = sum(x["amount"] for x in items if x["type"] == "expense")
            net = inc - exp
            reply = (
                f"สรุปยอดวันนี้{owner_tag} ({today_str})\n"
                f"• รายรับ: +{format_currency(inc)} บาท\n"
                f"• รายจ่าย: -{format_currency(exp)} บาท\n"
                f"• คงเหลือ: {format_currency(net)} บาท ({len(items)} รายการ)"
            )
            return {
                "action": "command",
                "command": "summary_today",
                "reply": reply,
                "dashboard_url": dashboard_url,
            }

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
                f"สรุปยอดเดือน {target_month}{owner_tag}",
                f"• รายรับรวม: +{format_currency(summary['total_income'])} บาท",
                f"• รายจ่ายรวม: -{format_currency(summary['total_expense'])} บาท",
                f"• คงเหลือสุทธิ: {format_currency(summary['net_balance'])} บาท",
            ]
            if top_lines:
                lines.append("หมวดรายจ่ายสูงสุด:")
                lines.extend(top_lines)
            lines.append(f"ดูกราฟทั้งหมด: {dashboard_url}")
            return {
                "action": "command",
                "command": "summary_month",
                "reply": "\n".join(lines),
                "dashboard_url": dashboard_url,
            }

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
            user_name=user_name,
            chat_type="group" if is_group else "personal",
        )
        today_items = repo.list_by_prefix(ledger_id, today_str)
        today_expense = sum(x["amount"] for x in today_items if x["type"] == "expense")
        today_income = sum(x["amount"] for x in today_items if x["type"] == "income")

        if parsed.tx_type == "income":
            reply = (
                f"✅ บันทึกรายรับแล้ว{owner_tag}\n"
                f"• {parsed.description}: +{format_currency(parsed.amount)} บาท\n"
                f"• หมวด: {parsed.category}\n"
                f"รายรับวันนี้รวม: +{format_currency(today_income)} บาท"
            )
        else:
            reply = (
                f"✅ บันทึกรายจ่ายแล้ว{owner_tag}\n"
                f"• {parsed.description}: -{format_currency(parsed.amount)} บาท\n"
                f"• หมวด: {parsed.category}\n"
                f"รายจ่ายวันนี้รวม: -{format_currency(today_expense)} บาท"
            )
        return {
            "action": "recorded",
            "transaction": saved,
            "reply": reply,
            "dashboard_url": dashboard_url,
        }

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
    channel_secret = get_setting("LINE_CHANNEL_SECRET")
    channel_access_token = get_setting("LINE_CHANNEL_ACCESS_TOKEN")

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
        source_type = source_info.get("type", "user")
        is_group = source_type in ("group", "room")
        ledger_id = _resolve_ledger_id(source_info)
        user_id = source_info.get("userId", "")
        group_id = source_info.get("groupId", "")
        room_id = source_info.get("roomId", "")

        # Pre-check parse before calling LINE Profile API so ignored chat messages stay ultra fast
        if parse_message(text, require_prefix=is_group) is None:
            results.append({"action": "ignored", "reply": None})
            continue

        user_name = get_user_display_name(
            user_id=user_id,
            channel_access_token=channel_access_token,
            group_id=group_id,
            room_id=room_id,
        )

        outcome = process_text_message(
            text=text,
            ledger_id=ledger_id,
            user_id=user_id,
            user_name=user_name,
            source="line",
            is_group=is_group,
        )
        results.append(outcome)

        reply_token = line_event.get("replyToken", "")
        if outcome.get("reply") and reply_token and channel_access_token:
            quick_replies = build_quick_reply_items(
                is_group=is_group,
                dashboard_url=outcome.get("dashboard_url", ""),
            )
            reply_text(
                reply_token,
                outcome["reply"],
                channel_access_token,
                quick_reply_items=quick_replies,
            )

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"ok": True, "processed": len(results)}, ensure_ascii=False),
    }
