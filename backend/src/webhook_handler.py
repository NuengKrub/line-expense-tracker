"""AWS Lambda handler for LINE Messaging API Webhook (POST /webhook).

Supports:
  - Text messages:
      * 1-on-1 chat: works WITHOUT prefix (e.g. "ค่าขนม 50", "ค่ากาแฟ 75 kbank")
      * Group/Room chat: REQUIRES prefix (#, ., /, +, -) so casual chat is ignored
  - Bank slip images (message.type == "image"):
      * Downloads image from LINE Content API and parses via Gemini Vision
      * Auto-detects paying bank, amount, recipient/memo, slip date/time, and Ref ID
      * Prevents duplicate slip recording via Ref ID check
      * Non-slip photos are ignored in group chats and politely reported in 1-on-1 chat
  - Per-user ledger isolation (every user's records stay under their own LINE userId)
  - Quick Reply menu buttons attached to every bot response
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import Any
from urllib.parse import quote

from config import get_setting, sign_ledger
from db import compute_summary, get_repository, now_bangkok
from line_client import (
    build_quick_reply_items,
    get_message_content,
    get_user_display_name,
    reply_text,
    verify_signature,
)
from parser import ParsedCommand, ParsedTransaction, format_currency, parse_message
from slip_reader import ParsedSlip, read_slip_image

logger = logging.getLogger(__name__)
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
        sig = sign_ledger(ledger_id)
        if sig:
            return f"{base}/?ledger={quote(ledger_id)}&sig={sig}"
        return f"{base}/?ledger={quote(ledger_id)}"
    return base


def _format_help(dashboard_url: str, *, is_group: bool) -> str:
    p = "#" if is_group else ""
    mode_note = (
        "ในกลุ่มแชทให้ขึ้นต้นด้วย # (หรือ . / + -) เพื่อแยกจากข้อความคุยทั่วไป\nข้อมูลของแต่ละคนจะแยกเก็บเป็นของใครของมันไม่ปนกันครับ"
        if is_group
        else "ในแชทส่วนตัวพิมพ์รายการ + จำนวนเงิน หรือส่งรูปสลิปโอนเงินเข้ามาได้เลย!"
    )
    lines = [
        "วิธีบันทึก รายรับ-รายจ่าย",
        mode_note,
        "",
        "ส่งรูปสลิปธนาคาร:",
        "• แนบรูปสลิป (K PLUS, SCB, กรุงไทย, กรุงเทพ, กรุงศรี, ttb, ออมสิน ฯลฯ) ระบบจะอ่านยอดเงิน ชื่อธนาคาร และกันบันทึกซ้ำให้อัตโนมัติ",
        "",
        "ตัวอย่างพิมพ์เอง:",
        f"• {p}เงินเดือน 45000",
        f"• {p}ค่าขนม 50",
        f"• {p}ค่ากาแฟ 75 kbank (ระบุธนาคารต่อท้ายได้)",
        f"• {p}ค่าทางด่วน 50 scb",
        f"• {p}ให้เงินลูก 200",
        "",
        "คำสั่งลัด (หรือกดปุ่มด้านล่าง):",
        f"• {p}สรุปวันนี้ — ยอดวันนี้",
        f"• {p}สรุป — ยอดเดือนนี้",
        f"• {p}สรุปธนาคาร — ยอดใช้จ่ายแยกตามธนาคาร",
        f"• {p}ลบล่าสุด — ยกเลิกรายการล่าสุด",
        f"• {p}เปิดกราฟ — เปิดตารางและกราฟ ({dashboard_url})",
    ]
    return "\n".join(lines)


def process_slip_result(
    *,
    slip: ParsedSlip,
    ledger_id: str = "default",
    user_id: str = "",
    user_name: str = "",
    is_group: bool = False,
) -> dict[str, Any]:
    """Persist a parsed bank slip (with duplicate Ref ID check) and build bot reply."""
    repo = get_repository()
    dashboard_url = _build_dashboard_link(ledger_id)
    owner_tag = f" ({user_name})" if user_name else ""

    if not slip.is_slip:
        if is_group:
            return {"action": "ignored", "reply": None, "dashboard_url": dashboard_url}
        return {
            "action": "not_a_slip",
            "dashboard_url": dashboard_url,
            "reply": "ℹ️ รูปนี้ไม่ใช่สลิปโอนเงิน หรือไม่สามารถอ่านยอดเงินได้ชัดเจนครับ",
        }

    # Duplicate check by Ref ID
    if slip.ref_id:
        existing = repo.find_by_ref_id(ledger_id, slip.ref_id)
        if existing:
            bank_tag = f" [{existing['bank']}]" if existing.get("bank") else ""
            return {
                "action": "duplicate_slip",
                "existing": existing,
                "dashboard_url": dashboard_url,
                "reply": (
                    f"⚠️ สลิปนี้ถูกบันทึกไปแล้วครับ{owner_tag}\n"
                    f"• {existing['description']}: {format_currency(existing['amount'])} บาท{bank_tag}\n"
                    f"• Ref: {slip.ref_id}"
                ),
            }

    raw_label = f"[สลิป{(' ' + slip.bank) if slip.bank else ''}] {slip.description}"
    saved = repo.add_transaction(
        ledger_id=ledger_id,
        tx_type=slip.tx_type,
        category=slip.category,
        bank=slip.bank,
        ref_id=slip.ref_id,
        description=slip.description,
        amount=slip.amount,
        raw_text=raw_label,
        source="line-slip",
        user_id=user_id,
        user_name=user_name,
        chat_type="group" if is_group else "personal",
        created_at=slip.tx_datetime,
    )

    today_str = now_bangkok().strftime("%Y-%m-%d")
    today_items = repo.list_by_prefix(ledger_id, today_str)
    today_expense = sum(x["amount"] for x in today_items if x["type"] == "expense")
    today_income = sum(x["amount"] for x in today_items if x["type"] == "income")

    sign = "+" if slip.tx_type == "income" else "-"
    kind_label = "รายรับ" if slip.tx_type == "income" else "รายจ่าย"
    bank_line = f"• ธนาคาร: {slip.bank}\n" if slip.bank else ""
    slip_date_line = f"• วันที่สลิป: {saved['tx_date']} {saved['created_at'][11:16]} น.\n"
    today_line = (
        f"รายรับวันนี้รวม: +{format_currency(today_income)} บาท"
        if slip.tx_type == "income"
        else f"รายจ่ายวันนี้รวม: -{format_currency(today_expense)} บาท"
    )

    reply = (
        f"✅ บันทึก{kind_label}จากสลิปแล้ว{owner_tag}\n"
        f"• {slip.description}: {sign}{format_currency(slip.amount)} บาท\n"
        f"{bank_line}"
        f"• หมวด: {slip.category}\n"
        f"{slip_date_line}"
        f"{today_line}"
    )
    return {
        "action": "recorded_slip",
        "transaction": saved,
        "reply": reply,
        "dashboard_url": dashboard_url,
    }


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
            bank_tag = f" [{deleted['bank']}]" if deleted.get("bank") else ""
            return {
                "action": "command",
                "command": "undo",
                "deleted": deleted,
                "dashboard_url": dashboard_url,
                "reply": (
                    f"ลบรายการล่าสุดแล้ว{owner_tag}:\n"
                    f"• {label}: {deleted['description']} {format_currency(deleted['amount'])} บาท{bank_tag}"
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

        if parsed.command == "summary_banks":
            target_month = parsed.argument if MONTH_RE.match(parsed.argument) else month_str
            month_items = repo.list_by_prefix(ledger_id, target_month)
            summary = compute_summary(month_items, month_items, target_month)
            banks = summary.get("expense_by_bank") or []
            if not banks:
                return {
                    "action": "command",
                    "command": "summary_banks",
                    "dashboard_url": dashboard_url,
                    "reply": f"ยังไม่มีรายจ่ายในเดือน {target_month}{owner_tag} ครับ",
                }
            lines = [
                f"สรุปรายจ่ายแยกตามธนาคาร ({target_month}){owner_tag}",
                f"รายจ่ายรวมทั้งหมด: -{format_currency(summary['total_expense'])} บาท",
                "",
            ]
            for b in banks:
                lines.append(
                    f"• {b['bank']}: -{format_currency(b['total'])} บาท ({b['pct']}% · {b['count']} รายการ)"
                )
            lines.append(f"\nดูกราฟทั้งหมด: {dashboard_url}")
            return {
                "action": "command",
                "command": "summary_banks",
                "reply": "\n".join(lines),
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
            bank=parsed.bank,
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
        bank_line = f"• ธนาคาร: {parsed.bank}\n" if parsed.bank else ""

        if parsed.tx_type == "income":
            reply = (
                f"✅ บันทึกรายรับแล้ว{owner_tag}\n"
                f"• {parsed.description}: +{format_currency(parsed.amount)} บาท\n"
                f"{bank_line}"
                f"• หมวด: {parsed.category}\n"
                f"รายรับวันนี้รวม: +{format_currency(today_income)} บาท"
            )
        else:
            reply = (
                f"✅ บันทึกรายจ่ายแล้ว{owner_tag}\n"
                f"• {parsed.description}: -{format_currency(parsed.amount)} บาท\n"
                f"{bank_line}"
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
        msg_type = message.get("type", "")
        source_info = line_event.get("source") or {}
        source_type = source_info.get("type", "user")
        is_group = source_type in ("group", "room")
        ledger_id = _resolve_ledger_id(source_info)
        user_id = source_info.get("userId", "")
        group_id = source_info.get("groupId", "")
        room_id = source_info.get("roomId", "")
        reply_token = line_event.get("replyToken", "")

        outcome: dict[str, Any] = {"action": "ignored", "reply": None}

        if msg_type == "text":
            text = message.get("text", "")
            if parse_message(text, require_prefix=is_group) is None:
                results.append(outcome)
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

        elif msg_type == "image":
            gemini_key = get_setting("GEMINI_API_KEY")
            dashboard_url = _build_dashboard_link(ledger_id)
            if not gemini_key:
                if not is_group:
                    outcome = {
                        "action": "slip_unconfigured",
                        "dashboard_url": dashboard_url,
                        "reply": "⚠️ ยังไม่ได้ตั้งค่า GEMINI_API_KEY ใน AWS SSM ครับ (รัน ./scripts/save_secrets.sh เพื่อเปิดใช้งานการอ่านสลิป)",
                    }
            else:
                try:
                    img_bytes, mime_type = get_message_content(
                        message.get("id", ""), channel_access_token
                    )
                    slip = read_slip_image(img_bytes, mime_type, gemini_key)
                    user_name = (
                        get_user_display_name(
                            user_id=user_id,
                            channel_access_token=channel_access_token,
                            group_id=group_id,
                            room_id=room_id,
                        )
                        if slip.is_slip
                        else ""
                    )
                    outcome = process_slip_result(
                        slip=slip,
                        ledger_id=ledger_id,
                        user_id=user_id,
                        user_name=user_name,
                        is_group=is_group,
                    )
                except Exception as exc:
                    logger.exception("Slip processing failed: %s", exc)
                    if not is_group:
                        outcome = {
                            "action": "slip_error",
                            "dashboard_url": dashboard_url,
                            "reply": "⚠️ อ่านรูปสลิปไม่สำเร็จชั่วคราว ลองส่งรูปอีกครั้งหรือพิมพ์ยอดเองได้เลยครับ",
                        }
        else:
            continue

        results.append(outcome)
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
