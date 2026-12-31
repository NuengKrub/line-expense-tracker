"""AWS EventBridge scheduled Lambda for automated LINE daily & monthly summaries.

Schedules (configured in template.yaml):
  - Daily Summary:   cron(0 14 * * ? *) UTC = 21:00 น. Thailand (UTC+7) every day
                     Pushes today's itemized recap to each active LINE user who has
                     at least 1 transaction today and daily_summary enabled.
  - Monthly Summary: cron(0 2 1 * ? *) UTC  = 09:00 น. Thailand (UTC+7) on the 1st
                     Pushes the previous month's full recap & savings rate to each
                     active LINE user who has transactions in that month and
                     monthly_summary enabled.
"""

from __future__ import annotations

import logging
from typing import Any

from urllib.parse import urlencode

from config import get_setting, sign_ledger
from db import (
    _previous_months,
    compute_budget_status,
    compute_summary,
    get_repository,
    now_bangkok,
)
from line_client import build_quick_reply_items, push_text
from parser import format_currency, get_category_emoji

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _build_signed_dashboard_url(base_url: str, ledger_id: str) -> str:
    clean_base = (base_url or "https://expense.nuengkrub.com").rstrip("/")
    sig = sign_ledger(ledger_id)
    if ledger_id and sig:
        return f"{clean_base}/?{urlencode({'ledger': ledger_id, 'sig': sig})}"
    if ledger_id:
        return f"{clean_base}/?{urlencode({'ledger': ledger_id})}"
    return clean_base


def _is_pushable_line_id(ledger_id: str) -> bool:
    """Only push to real LINE user/group/room IDs (U..., C..., R...), not local test ledgers."""
    return bool(ledger_id) and len(ledger_id) >= 10 and ledger_id[0] in ("U", "C", "R")


def _build_daily_push_message(
    *,
    ledger_id: str,
    display_name: str,
    date_str: str,
    day_items: list[dict[str, Any]],
    month_budget_status: dict[str, Any] | None,
    dashboard_url: str,
) -> str:
    chrono = list(reversed(day_items))
    inc = sum(x["amount"] for x in chrono if x["type"] == "income")
    exp = sum(x["amount"] for x in chrono if x["type"] == "expense")
    net = inc - exp
    net_emoji = "😊" if net >= 0 else "😅"
    owner_tag = f" ({display_name})" if display_name else ""

    lines = [f"🌙 สรุปรายรับ-รายจ่ายประจำวัน{owner_tag} ({date_str})"]
    max_show = 12
    for item in chrono[:max_show]:
        t_str = item["created_at"][11:16] if len(item["created_at"]) >= 16 else ""
        emoji = get_category_emoji(item["category"])
        sign = "+" if item["type"] == "income" else "-"
        bank_tag = f" [{item['bank']}]" if item.get("bank") else ""
        lines.append(
            f"• {t_str} {emoji} {item['description']}: {sign}{format_currency(item['amount'])} ฿{bank_tag}"
        )
    if len(chrono) > max_show:
        lines.append(f"  ...และอีก {len(chrono) - max_show} รายการ")

    lines.extend(
        [
            "━━━━━━━━━━",
            f"• 💰 รายรับวันนี้: +{format_currency(inc)} ฿",
            f"• 💸 รายจ่ายวันนี้: -{format_currency(exp)} ฿",
            f"• {net_emoji} คงเหลือวันนี้: {format_currency(net)} ฿ ({len(chrono)} รายการ)",
        ]
    )

    overall = (month_budget_status or {}).get("overall")
    if overall and overall["pct"] >= 80.0:
        icon = "🚨" if overall["status"] == "exceeded" else "⚠️"
        lines.append(
            f"{icon} งบเดือนนี้ใช้ไปแล้ว {overall['pct']}% ({format_currency(overall['spent'])}/{format_currency(overall['limit'])} ฿)"
        )

    sep = "&" if "?" in dashboard_url else "?"
    daily_link = f"{dashboard_url}{sep}view=daily&date={date_str}"
    lines.append(f"\n📊 ดูรายละเอียดวันนี้: {daily_link}")
    lines.append("(พิมพ์ 'แจ้งเตือน ปิด' หากไม่ต้องการรับสรุปอัตโนมัติ)")
    return "\n".join(lines)


def _build_monthly_push_message(
    *,
    display_name: str,
    month_str: str,
    summary: dict[str, Any],
    dashboard_url: str,
) -> str:
    owner_tag = f" ({display_name})" if display_name else ""
    be_year = int(month_str[:4]) + 543
    m_num = int(month_str[5:7])
    thai_months = [
        "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
        "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
    ]
    month_title = f"{thai_months[m_num - 1]} {be_year}"
    net_emoji = "🎉" if summary["net_balance"] >= 0 else "😅"

    lines = [
        f"📆 สรุปปิดยอดประจำเดือน {month_title}{owner_tag}",
        f"• 💰 รายรับรวม: +{format_currency(summary['total_income'])} ฿",
        f"• 💸 รายจ่ายรวม: -{format_currency(summary['total_expense'])} ฿",
        f"• {net_emoji} คงเหลือสุทธิ: {format_currency(summary['net_balance'])} ฿ (ออม {summary['savings_rate']}%)",
        f"• 📝 จำนวนทั้งหมด: {summary['tx_count']} รายการ (เฉลี่ย {format_currency(summary['avg_daily_expense'])} ฿/วัน)",
    ]

    top_cats = (summary.get("expense_categories") or [])[:3]
    if top_cats:
        lines.append("\n🏷️ หมวดรายจ่ายสูงสุด:")
        for c in top_cats:
            lines.append(
                f"  - {get_category_emoji(c['category'])} {c['category']}: {format_currency(c['total'])} ฿ ({c['pct']}%)"
            )

    top_banks = [
        b for b in (summary.get("expense_by_bank") or []) if b["bank"] != "ไม่ระบุธนาคาร"
    ][:3]
    if top_banks:
        lines.append("\n🏦 ธนาคารที่ใช้จ่ายมากสุด:")
        for b in top_banks:
            lines.append(f"  - {b['bank']}: {format_currency(b['total'])} ฿ ({b['pct']}%)")

    lines.append(f"\n📈 ดูตารางและกราฟฉบับเต็ม: {dashboard_url}")
    return "\n".join(lines)


def run_scheduled_summary(
    *,
    mode: str = "daily",
    target_date: str | None = None,
    target_month: str | None = None,
    only_ledger_id: str | None = None,
    force_send_empty: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute scheduled daily or monthly summary push across opted-in ledgers."""
    repo = get_repository()
    access_token = get_setting("LINE_CHANNEL_ACCESS_TOKEN")
    base_url = get_setting("DASHBOARD_URL", "https://expense.nuengkrub.com").rstrip("/")

    now = now_bangkok()
    date_str = target_date or now.strftime("%Y-%m-%d")
    if target_month:
        month_str = target_month
    else:
        # Default monthly recap covers the previous calendar month
        month_str = _previous_months(now.strftime("%Y-%m"), 2)[0]

    ledgers = repo.list_ledgers()
    if only_ledger_id:
        ledgers = [l for l in ledgers if l["ledger_id"] == only_ledger_id] or [
            repo.get_ledger(only_ledger_id)
        ]

    pushed: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []

    for ledger in ledgers:
        ledger_id = ledger["ledger_id"]
        display_name = ledger.get("display_name", "")

        if not _is_pushable_line_id(ledger_id):
            skipped.append({"ledger_id": ledger_id, "reason": "non_line_ledger"})
            continue

        settings = repo.get_user_settings(ledger_id)
        notif = settings.get("notifications") or {}
        dashboard_url = _build_signed_dashboard_url(base_url, ledger_id)

        if mode == "monthly":
            if not notif.get("monthly_summary", True):
                skipped.append({"ledger_id": ledger_id, "reason": "monthly_disabled"})
                continue
            month_items = repo.list_by_prefix(ledger_id, month_str)
            if not month_items and not force_send_empty:
                skipped.append({"ledger_id": ledger_id, "reason": "no_transactions"})
                continue
            summary = compute_summary(month_items, month_items, month_str)
            text = _build_monthly_push_message(
                display_name=display_name,
                month_str=month_str,
                summary=summary,
                dashboard_url=dashboard_url,
            )
        else:
            if not notif.get("daily_summary", True):
                skipped.append({"ledger_id": ledger_id, "reason": "daily_disabled"})
                continue
            day_items = repo.list_by_prefix(ledger_id, date_str)
            if not day_items and not force_send_empty:
                skipped.append({"ledger_id": ledger_id, "reason": "no_transactions_today"})
                continue
            budgets = settings.get("budgets") or {}
            budget_status = None
            if float(budgets.get("monthly_total") or 0) > 0:
                month_items = repo.list_by_prefix(ledger_id, date_str[:7])
                m_sum = compute_summary(month_items, month_items, date_str[:7])
                budget_status = compute_budget_status(m_sum, budgets)
            text = _build_daily_push_message(
                ledger_id=ledger_id,
                display_name=display_name,
                date_str=date_str,
                day_items=day_items,
                month_budget_status=budget_status,
                dashboard_url=dashboard_url,
            )

        if dry_run:
            pushed.append({"ledger_id": ledger_id, "preview": text})
            continue

        if not access_token:
            errors.append({"ledger_id": ledger_id, "error": "Missing LINE_CHANNEL_ACCESS_TOKEN"})
            continue

        try:
            quick_replies = build_quick_reply_items(is_group=False, dashboard_url=dashboard_url)
            push_text(ledger_id, text, access_token, quick_reply_items=quick_replies)
            pushed.append({"ledger_id": ledger_id, "status": "sent"})
        except Exception as exc:
            logger.exception("Scheduled push failed for %s", ledger_id)
            errors.append({"ledger_id": ledger_id, "error": str(exc)})

    result = {
        "mode": mode,
        "target_period": month_str if mode == "monthly" else date_str,
        "pushed_count": len(pushed),
        "skipped_count": len(skipped),
        "error_count": len(errors),
        "pushed": pushed,
        "skipped": skipped,
        "errors": errors,
    }
    logger.info(
        "Scheduled summary done: mode=%s period=%s pushed=%d skipped=%d errors=%d",
        mode,
        result["target_period"],
        result["pushed_count"],
        result["skipped_count"],
        result["error_count"],
    )
    return result


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    payload = event if isinstance(event, dict) else {}
    mode = str(payload.get("mode") or "daily").strip().lower()
    if mode not in ("daily", "monthly"):
        mode = "daily"
    return run_scheduled_summary(
        mode=mode,
        target_date=payload.get("date"),
        target_month=payload.get("month"),
        only_ledger_id=payload.get("ledger_id"),
        force_send_empty=bool(payload.get("force_send_empty", False)),
        dry_run=bool(payload.get("dry_run", False)),
    )
