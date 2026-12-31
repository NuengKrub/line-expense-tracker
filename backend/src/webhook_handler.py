"""AWS Lambda handler for LINE Messaging API Webhook (POST /webhook).

Supports:
  - Single-line AND multi-line text messages (e.g. multiple expenses separated by newlines)
  - Per-user custom categories & keyword rules (saved from Dashboard Settings)
  - Monthly budget alerts (warning >= 80%, exceeded >= 100%) on text & slip expenses
  - Bank slip images via Gemini Vision with Ref ID duplicate prevention
  - Cute category & amount-tier emojis in all bot replies
  - Commands: สรุปวันนี้, สรุป, สรุปธนาคาร, สรุปปี, ลบล่าสุด, เปิดกราฟ, วิธีใช้
  - Per-user ledger isolation + HMAC-signed personal dashboard links
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from decimal import Decimal
from typing import Any
from urllib.parse import quote

from config import get_setting, sign_ledger
from db import (
    compute_budget_status,
    compute_summary,
    compute_yearly_summary,
    get_repository,
    now_bangkok,
)
from line_client import (
    build_quick_reply_items,
    get_message_content,
    get_user_display_name,
    reply_text,
    verify_signature,
)
from parser import (
    ParsedCommand,
    ParsedTransaction,
    classify_category,
    format_currency,
    get_amount_emoji,
    get_category_emoji,
    parse_message,
)
from slip_reader import ParsedSlip, read_slip_image

logger = logging.getLogger(__name__)
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
YEAR_RE = re.compile(r"^\d{4}$")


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


def _build_budget_alerts(
    repo: Any,
    ledger_id: str,
    month: str,
    budgets: dict[str, Any],
    touched_categories: set[str],
) -> list[str]:
    """Return cute warning/exceeded budget alert lines if thresholds are crossed."""
    if not budgets:
        return []
    has_overall = float(budgets.get("monthly_total") or 0) > 0
    cat_limits = budgets.get("categories") or {}
    relevant_cats = {c for c in touched_categories if float(cat_limits.get(c) or 0) > 0}
    if not has_overall and not relevant_cats:
        return []

    month_items = repo.list_by_prefix(ledger_id, month)
    summary = compute_summary(month_items, month_items, month)
    status = compute_budget_status(summary, budgets)

    alerts: list[str] = []
    overall = status.get("overall")
    if overall and overall["status"] == "exceeded":
        alerts.append(
            f"🚨 เกินงบรวมเดือนนี้แล้ว! ใช้ไป {format_currency(overall['spent'])} / {format_currency(overall['limit'])} ฿ ({overall['pct']}%)"
        )
    elif overall and overall["status"] == "warning":
        alerts.append(
            f"⚠️ งบรวมเดือนนี้ใช้ไปแล้ว {overall['pct']}% ({format_currency(overall['spent'])} / {format_currency(overall['limit'])} ฿)"
        )

    for cat_info in status.get("categories") or []:
        if cat_info["category"] not in relevant_cats:
            continue
        emoji = get_category_emoji(cat_info["category"])
        if cat_info["status"] == "exceeded":
            alerts.append(
                f"🚨 เกินงบหมวด {emoji} {cat_info['category']}! ({format_currency(cat_info['spent'])} / {format_currency(cat_info['limit'])} ฿ · {cat_info['pct']}%)"
            )
        elif cat_info["status"] == "warning":
            alerts.append(
                f"⚠️ งบหมวด {emoji} {cat_info['category']} ใช้ไปแล้ว {cat_info['pct']}% ({format_currency(cat_info['spent'])} / {format_currency(cat_info['limit'])} ฿)"
            )
    return alerts


def _format_help(dashboard_url: str, *, is_group: bool) -> str:
    p = "#" if is_group else ""
    mode_note = (
        "ในกลุ่มแชทขึ้นต้นด้วย # (หรือ . / + -) แยกจากข้อความคุยเล่น\nข้อมูลของแต่ละคนจะแยกเก็บเป็นส่วนตัวไม่ปนกันครับ"
        if is_group
        else "ในแชทส่วนตัวพิมพ์รายการ + จำนวนเงิน หรือส่งรูปสลิปโอนเงินได้เลยครับ!"
    )
    lines = [
        "📖 วิธีใช้งานบอทบันทึกการเงิน",
        mode_note,
        "",
        "📸 ส่งรูปสลิปธนาคาร:",
        "• แนบรูปสลิป (K PLUS, SCB, กรุงไทย, กรุงเทพ, กรุงศรี, ttb, ออมสิน ฯลฯ) ระบบอ่านยอด ธนาคาร และกันบันทึกซ้ำให้อัตโนมัติ",
        "",
        "✍️ พิมพ์ทีเดียวหลายบรรทัดก็ได้:",
        f"  {p}ข้าวเช้า 55",
        f"  {p}กาแฟ 75 kbank",
        f"  {p}ค่าทางด่วน 50 scb",
        "",
        "💰 รายรับ:",
        f"• {p}เงินเดือน 45000 / {p}เงินเก็บ 5000 / +ขายของ 800",
        "",
        "⚡ คำสั่งลัด (หรือกดปุ่มด้านล่าง):",
        f"• {p}สรุปวันนี้ / {p}รายวัน — รายละเอียดทุกรายการวันนี้",
        f"• {p}รายวัน เมื่อวาน / {p}รายวัน 30 — ดูรายละเอียดวันอื่น",
        f"• {p}สรุป — ยอดเดือนนี้",
        f"• {p}สรุปธนาคาร — ยอดแยกตามธนาคาร",
        f"• {p}สรุปปี — ยอดรวมทั้งปี",
        f"• {p}แจ้งเตือน — ดู/เปิด-ปิดสรุปอัตโนมัติ (21:00 น.)",
        f"• {p}ลบล่าสุด — ยกเลิกรายการล่าสุด",
        f"• {p}เปิดกราฟ — เปิดเว็บตาราง/กราฟ ({dashboard_url})",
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
    """Persist a parsed bank slip (applying custom rules, Ref ID dedup, and budget alerts)."""
    repo = get_repository()
    dashboard_url = _build_dashboard_link(ledger_id)
    owner_tag = f" ({user_name})" if user_name else ""

    if not slip.is_slip:
        if is_group:
            return {"action": "ignored", "reply": None, "dashboard_url": dashboard_url}
        return {
            "action": "not_a_slip",
            "dashboard_url": dashboard_url,
            "reply": "🤔 รูปนี้ไม่ใช่สลิปโอนเงิน หรือไม่สามารถอ่านยอดเงินได้ชัดเจนครับ",
        }

    if slip.ref_id:
        existing = repo.find_by_ref_id(ledger_id, slip.ref_id)
        if existing:
            bank_tag = f" 🏦 {existing['bank']}" if existing.get("bank") else ""
            return {
                "action": "duplicate_slip",
                "existing": existing,
                "dashboard_url": dashboard_url,
                "reply": (
                    f"⚠️ สลิปนี้บันทึกไปแล้วครับ{owner_tag}\n"
                    f"• {existing['description']}: {format_currency(existing['amount'])} ฿{bank_tag}\n"
                    f"• Ref: {slip.ref_id}"
                ),
            }

    settings = repo.get_user_settings(ledger_id)
    final_category = classify_category(
        slip.tx_type,
        f"{slip.memo} {slip.recipient} {slip.description}",
        suggested=slip.category,
        custom_rules=settings.get("custom_rules"),
        custom_categories=settings.get("custom_categories"),
    )

    raw_label = f"[สลิป{(' ' + slip.bank) if slip.bank else ''}] {slip.description}"
    saved = repo.add_transaction(
        ledger_id=ledger_id,
        tx_type=slip.tx_type,
        category=final_category,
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
    amt_emoji = get_amount_emoji(slip.tx_type, slip.amount)
    cat_emoji = get_category_emoji(final_category)

    lines = [
        f"{amt_emoji} บันทึก{kind_label}จากสลิปแล้ว{owner_tag}",
        f"• {slip.description}: {sign}{format_currency(slip.amount)} ฿",
    ]
    if slip.bank:
        lines.append(f"• 🏦 ธนาคาร: {slip.bank}")
    lines.append(f"• {cat_emoji} หมวด: {final_category}")
    lines.append(f"• 📅 วันที่สลิป: {saved['tx_date']} {saved['created_at'][11:16]} น.")
    if slip.tx_type == "income":
        lines.append(f"📈 รายรับวันนี้รวม: +{format_currency(today_income)} ฿")
    else:
        lines.append(f"📊 รายจ่ายวันนี้รวม: -{format_currency(today_expense)} ฿")
        alerts = _build_budget_alerts(
            repo, ledger_id, saved["month"], settings.get("budgets") or {}, {final_category}
        )
        if alerts:
            lines.append("")
            lines.extend(alerts)

    return {
        "action": "recorded_slip",
        "transaction": saved,
        "reply": "\n".join(lines),
        "dashboard_url": dashboard_url,
    }


def _parse_multiline_transactions(
    text: str,
    *,
    require_prefix: bool,
    custom_rules: list[dict[str, str]] | None,
    custom_categories: list[dict[str, str]] | None,
) -> list[ParsedTransaction]:
    """Parse multiple newline-separated expense/income lines in a single message."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if len(lines) < 2:
        return []
    parsed_items: list[ParsedTransaction] = []
    for ln in lines:
        res = parse_message(
            ln,
            require_prefix=require_prefix,
            custom_rules=custom_rules,
            custom_categories=custom_categories,
        )
        if isinstance(res, ParsedTransaction):
            parsed_items.append(res)
    return parsed_items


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
    """Core text processing logic (single-line, multi-line, commands, custom rules, budget alerts)."""
    repo = get_repository()
    dashboard_url = _build_dashboard_link(ledger_id)
    must_have_prefix = is_group if require_prefix is None else require_prefix
    settings = repo.get_user_settings(ledger_id)
    custom_rules = settings.get("custom_rules") or []
    custom_categories = settings.get("custom_categories") or []

    today_str = now_bangkok().strftime("%Y-%m-%d")
    month_str = today_str[:7]
    year_str = today_str[:4]
    owner_tag = f" ({user_name})" if user_name else ""

    # 1. Check multi-line batch transactions first (2+ lines)
    if "\n" in (text or ""):
        batch = _parse_multiline_transactions(
            text,
            require_prefix=must_have_prefix,
            custom_rules=custom_rules,
            custom_categories=custom_categories,
        )
        if batch:
            saved_list = []
            batch_inc = Decimal("0.00")
            batch_exp = Decimal("0.00")
            touched_exp_cats: set[str] = set()
            item_lines: list[str] = []

            for tx in batch:
                saved = repo.add_transaction(
                    ledger_id=ledger_id,
                    tx_type=tx.tx_type,
                    category=tx.category,
                    bank=tx.bank,
                    description=tx.description,
                    amount=tx.amount,
                    raw_text=tx.raw_text,
                    source=source,
                    user_id=user_id,
                    user_name=user_name,
                    chat_type="group" if is_group else "personal",
                )
                saved_list.append(saved)
                cat_emoji = get_category_emoji(tx.category)
                bank_tag = f" [{tx.bank}]" if tx.bank else ""
                if tx.tx_type == "income":
                    batch_inc += tx.amount
                    item_lines.append(
                        f"• {cat_emoji} {tx.description}: +{format_currency(tx.amount)} ฿{bank_tag}"
                    )
                else:
                    batch_exp += tx.amount
                    touched_exp_cats.add(tx.category)
                    item_lines.append(
                        f"• {cat_emoji} {tx.description}: -{format_currency(tx.amount)} ฿{bank_tag}"
                    )

            today_items = repo.list_by_prefix(ledger_id, today_str)
            today_expense = sum(x["amount"] for x in today_items if x["type"] == "expense")
            today_income = sum(x["amount"] for x in today_items if x["type"] == "income")

            header_emoji = (
                get_amount_emoji("expense", batch_exp)
                if batch_exp >= batch_inc
                else get_amount_emoji("income", batch_inc)
            )
            lines = [f"{header_emoji} บันทึกครบ {len(saved_list)} รายการแล้ว{owner_tag}"]
            lines.extend(item_lines)
            if batch_inc > 0:
                lines.append(f"📈 รับเพิ่มรอบนี้: +{format_currency(batch_inc)} ฿ (วันนี้ +{format_currency(today_income)} ฿)")
            if batch_exp > 0:
                lines.append(f"📊 จ่ายเพิ่มรอบนี้: -{format_currency(batch_exp)} ฿ (วันนี้ -{format_currency(today_expense)} ฿)")
                alerts = _build_budget_alerts(
                    repo, ledger_id, month_str, settings.get("budgets") or {}, touched_exp_cats
                )
                if alerts:
                    lines.append("")
                    lines.extend(alerts)

            return {
                "action": "recorded",
                "count": len(saved_list),
                "transaction": saved_list[-1],
                "transactions": saved_list,
                "reply": "\n".join(lines),
                "dashboard_url": dashboard_url,
            }

    # 2. Single-line parse
    parsed = parse_message(
        text,
        require_prefix=must_have_prefix,
        custom_rules=custom_rules,
        custom_categories=custom_categories,
    )
    if parsed is None:
        return {"action": "ignored", "reply": None}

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
                "reply": f"📈 เปิดดูตารางและกราฟส่วนตัว{owner_tag}ได้ที่:\n{dashboard_url}",
                "dashboard_url": dashboard_url,
            }

        if parsed.command == "undo":
            deleted = repo.delete_latest(ledger_id)
            if not deleted:
                return {
                    "action": "command",
                    "command": "undo",
                    "reply": f"📭 ยังไม่มีรายการให้ลบครับ{owner_tag}",
                    "dashboard_url": dashboard_url,
                }
            label = "รายรับ" if deleted["type"] == "income" else "รายจ่าย"
            bank_tag = f" 🏦 {deleted['bank']}" if deleted.get("bank") else ""
            cat_emoji = get_category_emoji(deleted["category"])
            return {
                "action": "command",
                "command": "undo",
                "deleted": deleted,
                "dashboard_url": dashboard_url,
                "reply": (
                    f"🗑️ ลบรายการล่าสุดแล้ว{owner_tag}:\n"
                    f"• {cat_emoji} {label}: {deleted['description']} {format_currency(deleted['amount'])} ฿{bank_tag}"
                ),
            }

        if parsed.command in ("summary_today", "summary_day"):
            arg = parsed.argument.strip()
            target_date = today_str
            if arg in ("เมื่อวาน", "yesterday"):
                from datetime import timedelta as _td  # noqa: PLC0415

                target_date = (now_bangkok() - _td(days=1)).strftime("%Y-%m-%d")
            elif re.match(r"^\d{4}-\d{2}-\d{2}$", arg):
                yr = int(arg[:4])
                target_date = f"{yr - 543:04d}{arg[4:]}" if yr >= 2400 else arg
            elif re.match(r"^\d{1,2}$", arg):
                day_num = int(arg)
                if 1 <= day_num <= 31:
                    target_date = f"{month_str}-{day_num:02d}"

            items = repo.list_by_prefix(ledger_id, target_date)
            # Show chronological order (morning -> evening) for easy daily reading
            chrono = list(reversed(items))
            inc = sum(x["amount"] for x in chrono if x["type"] == "income")
            exp = sum(x["amount"] for x in chrono if x["type"] == "expense")
            net = inc - exp
            net_emoji = "😊" if net >= 0 else "😅"

            lines = [f"📅 รายละเอียดประจำวัน{owner_tag} ({target_date})"]
            if not chrono:
                lines.append("• ยังไม่มีรายการในวันนี้ครับ")
            else:
                max_show = 25
                for item in chrono[:max_show]:
                    t_str = item["created_at"][11:16] if len(item["created_at"]) >= 16 else ""
                    emoji = get_category_emoji(item["category"])
                    sign = "+" if item["type"] == "income" else "-"
                    bank_tag = f" [{item['bank']}]" if item.get("bank") else ""
                    lines.append(
                        f"• {t_str} {emoji} {item['description']}: {sign}{format_currency(item['amount'])} ฿{bank_tag}"
                    )
                if len(chrono) > max_show:
                    lines.append(f"  ...และอีก {len(chrono) - max_show} รายการ (ดูทั้งหมดในเว็บ)")
                lines.append("━━━━━━━━━━")

            lines.extend(
                [
                    f"• 💰 รายรับ: +{format_currency(inc)} ฿",
                    f"• 💸 รายจ่าย: -{format_currency(exp)} ฿",
                    f"• {net_emoji} คงเหลือ: {format_currency(net)} ฿ ({len(chrono)} รายการ)",
                ]
            )
            return {
                "action": "command",
                "command": parsed.command,
                "date": target_date,
                "reply": "\n".join(lines),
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
                    "reply": f"🏦 ยังไม่มีรายจ่ายในเดือน {target_month}{owner_tag} ครับ",
                }
            lines = [
                f"🏦 สรุปรายจ่ายแยกตามธนาคาร ({target_month}){owner_tag}",
                f"💸 รายจ่ายรวมทั้งหมด: -{format_currency(summary['total_expense'])} ฿",
                "",
            ]
            for b in banks:
                lines.append(
                    f"• {b['bank']}: -{format_currency(b['total'])} ฿ ({b['pct']}% · {b['count']} รายการ)"
                )
            lines.append(f"\n📈 ดูกราฟทั้งหมด: {dashboard_url}")
            return {
                "action": "command",
                "command": "summary_banks",
                "reply": "\n".join(lines),
                "dashboard_url": dashboard_url,
            }

        if parsed.command == "summary_year":
            raw_yr = parsed.argument.strip()
            target_year = raw_yr if YEAR_RE.match(raw_yr) else year_str
            # Convert Buddhist year e.g. "2569" -> "2026"
            if int(target_year) >= 2400:
                target_year = str(int(target_year) - 543)
            year_items = repo.list_range(ledger_id, f"{target_year}-01", f"{target_year}-12")
            yearly = compute_yearly_summary(year_items, target_year)
            be_year = int(target_year) + 543
            lines = [
                f"📆 สรุปยอดทั้งปี {be_year} ({target_year}){owner_tag}",
                f"• 💰 รายรับทั้งปี: +{format_currency(yearly['total_income'])} ฿",
                f"• 💸 รายจ่ายทั้งปี: -{format_currency(yearly['total_expense'])} ฿",
                f"• 🐷 คงเหลือสุทธิ: {format_currency(yearly['net_balance'])} ฿ (ออม {yearly['savings_rate']}%)",
                f"• 📝 ทั้งหมด {yearly['tx_count']} รายการ",
            ]
            top_cats = yearly["expense_categories"][:3]
            if top_cats:
                lines.append("หมวดจ่ายสูงสุดทั้งปี:")
                for c in top_cats:
                    lines.append(
                        f"  {get_category_emoji(c['category'])} {c['category']}: {format_currency(c['total'])} ฿ ({c['pct']}%)"
                    )
            lines.append(f"\n📈 ดูกราฟรายปี: {dashboard_url}")
            return {
                "action": "command",
                "command": "summary_year",
                "reply": "\n".join(lines),
                "dashboard_url": dashboard_url,
            }

        if parsed.command == "summary_month":
            target_month = parsed.argument if MONTH_RE.match(parsed.argument) else month_str
            month_items = repo.list_by_prefix(ledger_id, target_month)
            summary = compute_summary(month_items, month_items, target_month)
            top_cats = summary["expense_categories"][:3]
            lines = [
                f"📊 สรุปยอดเดือน {target_month}{owner_tag}",
                f"• 💰 รายรับรวม: +{format_currency(summary['total_income'])} ฿",
                f"• 💸 รายจ่ายรวม: -{format_currency(summary['total_expense'])} ฿",
                f"• 🐷 คงเหลือสุทธิ: {format_currency(summary['net_balance'])} ฿",
            ]
            if top_cats:
                lines.append("หมวดรายจ่ายสูงสุด:")
                for c in top_cats:
                    lines.append(
                        f"  {get_category_emoji(c['category'])} {c['category']}: {format_currency(c['total'])} ฿ ({c['pct']}%)"
                    )
            lines.append(f"📈 ดูกราฟทั้งหมด: {dashboard_url}")
            return {
                "action": "command",
                "command": "summary_month",
                "reply": "\n".join(lines),
                "dashboard_url": dashboard_url,
            }

        if parsed.command == "notifications":
            arg = parsed.argument.strip().lower()
            notif = dict(settings.get("notifications") or {"daily_summary": True, "monthly_summary": True})
            changed = False

            is_on = any(w in arg for w in ("เปิด", "on", "enable", "true", "1"))
            arg_without_open = arg.replace("เปิด", "")
            is_off = any(w in arg_without_open for w in ("ปิด", "off", "disable", "false", "0"))
            only_daily = any(w in arg for w in ("รายวัน", "วัน", "daily"))
            only_monthly = any(w in arg for w in ("รายเดือน", "เดือน", "monthly"))

            if is_on or is_off:
                new_val = True if is_on and not is_off else False
                if only_daily and not only_monthly:
                    notif["daily_summary"] = new_val
                elif only_monthly and not only_daily:
                    notif["monthly_summary"] = new_val
                else:
                    notif["daily_summary"] = new_val
                    notif["monthly_summary"] = new_val
                settings["notifications"] = notif
                settings = repo.save_user_settings(ledger_id, settings)
                notif = settings["notifications"]
                changed = True

            d_state = "✅ เปิด (21:00 น. เฉพาะวันที่มีรายการ)" if notif.get("daily_summary", True) else "🔕 ปิด"
            m_state = "✅ เปิด (วันที่ 1 เวลา 09:00 น.)" if notif.get("monthly_summary", True) else "🔕 ปิด"
            header = f"🔔 อัปเดตการแจ้งเตือนอัตโนมัติแล้ว{owner_tag}" if changed else f"🔔 สถานะการแจ้งเตือนอัตโนมัติ{owner_tag}"
            lines = [
                header,
                f"• สรุปประจำวัน: {d_state}",
                f"• สรุปปิดยอดเดือน: {m_state}",
                "",
                "วิธีเปลี่ยนตั้งค่า:",
                "• พิมพ์ 'แจ้งเตือน เปิด' หรือ 'แจ้งเตือน ปิด'",
                "• พิมพ์ 'แจ้งเตือน รายวัน ปิด' หรือ 'แจ้งเตือน รายเดือน ปิด'",
            ]
            return {
                "action": "command",
                "command": "notifications",
                "notifications": notif,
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

        amt_emoji = get_amount_emoji(parsed.tx_type, parsed.amount)
        cat_emoji = get_category_emoji(parsed.category)
        kind_label = "รายรับ" if parsed.tx_type == "income" else "รายจ่าย"
        sign = "+" if parsed.tx_type == "income" else "-"

        lines = [
            f"{amt_emoji} บันทึก{kind_label}แล้ว{owner_tag}",
            f"• {parsed.description}: {sign}{format_currency(parsed.amount)} ฿",
        ]
        if parsed.bank:
            lines.append(f"• 🏦 ธนาคาร: {parsed.bank}")
        lines.append(f"• {cat_emoji} หมวด: {parsed.category}")

        if parsed.tx_type == "income":
            lines.append(f"📈 รายรับวันนี้รวม: +{format_currency(today_income)} ฿")
        else:
            lines.append(f"📊 รายจ่ายวันนี้รวม: -{format_currency(today_expense)} ฿")
            alerts = _build_budget_alerts(
                repo, ledger_id, month_str, settings.get("budgets") or {}, {parsed.category}
            )
            if alerts:
                lines.append("")
                lines.extend(alerts)

        return {
            "action": "recorded",
            "transaction": saved,
            "reply": "\n".join(lines),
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
            # Fast pre-check so normal group chatter avoids unnecessary Profile API calls
            has_candidate = (
                any(
                    parse_message(ln, require_prefix=is_group) is not None
                    for ln in text.splitlines()
                    if ln.strip()
                )
                if "\n" in text
                else parse_message(text, require_prefix=is_group) is not None
            )
            if not has_candidate:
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
            # 1-on-1 chats use the persistent Rich Menu; keep Quick Reply only in group/room chats.
            quick_replies = (
                build_quick_reply_items(
                    is_group=True,
                    dashboard_url=outcome.get("dashboard_url", ""),
                )
                if is_group
                else None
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
