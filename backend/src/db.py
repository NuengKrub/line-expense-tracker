"""Storage repository supporting Amazon DynamoDB (production) and SQLite (local/tests).

Features:
  - Per-user ledger isolation (PK = LEDGER#<userId>) so group chat users never mix data
  - Transaction CRUD including Edit (update_transaction with safe date-change handling)
  - Per-user settings (SK = SETTINGS#MAIN) for monthly budgets, custom categories & keyword rules
  - Bank tracking (bank field + expense_by_bank / income_by_bank summary aggregations)
  - Yearly summary aggregation (12-month breakdown, category & bank totals)
  - O(1) duplicate slip prevention via REF#<ref_id> markers (cleaned up on delete/undo)
  - Asia/Bangkok (UTC+7) timestamps so daily/monthly summaries align with Thailand time
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

BANGKOK_TZ = timezone(timedelta(hours=7))
LEDGER_META_PK = "META#LEDGERS"
SETTINGS_SK = "SETTINGS#MAIN"
UNSPECIFIED_BANK_LABEL = "ไม่ระบุธนาคาร"


def now_bangkok() -> datetime:
    return datetime.now(BANGKOK_TZ)


def format_iso_bangkok(dt: datetime | None = None) -> str:
    current = dt.astimezone(BANGKOK_TZ) if dt else now_bangkok()
    return current.replace(microsecond=0).isoformat()


def _to_float(val: Any) -> float:
    return round(float(Decimal(str(val))), 2)


def default_user_settings() -> dict[str, Any]:
    return {
        "budgets": {
            "monthly_total": 0.0,
            "categories": {},
        },
        "custom_categories": [],
        "custom_rules": [],
        "notifications": {
            "daily_summary": True,
            "monthly_summary": True,
        },
    }


def sanitize_user_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Validate and normalize per-user budgets, custom categories, rules, and notifications."""
    base = default_user_settings()
    if not isinstance(raw, dict):
        return base

    raw_budgets = raw.get("budgets") if isinstance(raw.get("budgets"), dict) else {}
    try:
        monthly_total = max(0.0, round(float(raw_budgets.get("monthly_total") or 0), 2))
    except (ValueError, TypeError):
        monthly_total = 0.0

    clean_cat_budgets: dict[str, float] = {}
    raw_cat_map = raw_budgets.get("categories") if isinstance(raw_budgets.get("categories"), dict) else {}
    for k, v in raw_cat_map.items():
        name = str(k or "").strip()[:50]
        if not name:
            continue
        try:
            amt = round(float(v or 0), 2)
        except (ValueError, TypeError):
            continue
        if amt > 0:
            clean_cat_budgets[name] = amt

    clean_categories: list[dict[str, str]] = []
    seen_cats: set[tuple[str, str]] = set()
    for entry in raw.get("custom_categories") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()[:50]
        tx_type = "income" if str(entry.get("type") or "").lower() == "income" else "expense"
        if name and (name, tx_type) not in seen_cats:
            seen_cats.add((name, tx_type))
            clean_categories.append({"name": name, "type": tx_type})

    clean_rules: list[dict[str, str]] = []
    seen_kw: set[str] = set()
    for entry in raw.get("custom_rules") or []:
        if not isinstance(entry, dict):
            continue
        kw = " ".join(str(entry.get("keyword") or "").strip().split())[:50]
        cat = str(entry.get("category") or "").strip()[:50]
        tx_type = "income" if str(entry.get("type") or "").lower() == "income" else "expense"
        if kw and cat and kw.lower() not in seen_kw:
            seen_kw.add(kw.lower())
            clean_rules.append({"keyword": kw, "category": cat, "type": tx_type})

    raw_notif = raw.get("notifications") if isinstance(raw.get("notifications"), dict) else {}
    daily_summary = (
        bool(raw_notif["daily_summary"])
        if "daily_summary" in raw_notif
        else True
    )
    monthly_summary = (
        bool(raw_notif["monthly_summary"])
        if "monthly_summary" in raw_notif
        else True
    )

    return {
        "budgets": {
            "monthly_total": monthly_total,
            "categories": clean_cat_budgets,
        },
        "custom_categories": clean_categories[:50],
        "custom_rules": clean_rules[:100],
        "notifications": {
            "daily_summary": daily_summary,
            "monthly_summary": monthly_summary,
        },
    }


def compute_budget_status(summary: dict[str, Any], budgets: dict[str, Any] | None) -> dict[str, Any]:
    """Compute progress %, remaining amount, and alert level for overall and category budgets."""
    cfg = budgets if isinstance(budgets, dict) else {}
    monthly_limit = float(cfg.get("monthly_total") or 0)
    cat_limits: dict[str, float] = cfg.get("categories") if isinstance(cfg.get("categories"), dict) else {}

    def _status(pct: float) -> str:
        if pct >= 100.0:
            return "exceeded"
        if pct >= 80.0:
            return "warning"
        return "ok"

    overall = None
    if monthly_limit > 0:
        spent = float(summary.get("total_expense") or 0)
        pct = round((spent / monthly_limit) * 100.0, 1)
        overall = {
            "limit": round(monthly_limit, 2),
            "spent": round(spent, 2),
            "remaining": round(monthly_limit - spent, 2),
            "pct": pct,
            "status": _status(pct),
        }

    spent_by_cat = {
        c["category"]: float(c["total"]) for c in (summary.get("expense_categories") or [])
    }
    categories = []
    for cat_name, limit_val in cat_limits.items():
        limit = float(limit_val or 0)
        if limit <= 0:
            continue
        spent = spent_by_cat.get(cat_name, 0.0)
        pct = round((spent / limit) * 100.0, 1)
        categories.append(
            {
                "category": cat_name,
                "limit": round(limit, 2),
                "spent": round(spent, 2),
                "remaining": round(limit - spent, 2),
                "pct": pct,
                "status": _status(pct),
            }
        )
    categories.sort(key=lambda x: x["pct"], reverse=True)
    return {"overall": overall, "categories": categories}


def _normalize_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "pk": item["pk"],
        "sk": item["sk"],
        "tx_id": item["tx_id"],
        "type": item["type"],
        "category": item["category"],
        "bank": item.get("bank", ""),
        "ref_id": item.get("ref_id", ""),
        "description": item["description"],
        "amount": _to_float(item["amount"]),
        "raw_text": item.get("raw_text", ""),
        "tx_date": item["tx_date"],
        "month": item["month"],
        "source": item.get("source", "line"),
        "user_id": item.get("user_id", ""),
        "user_name": item.get("user_name", ""),
        "chat_type": item.get("chat_type", "personal"),
        "created_at": item["created_at"],
    }


def _previous_months(month: str, count: int = 6) -> list[str]:
    year, mon = map(int, month.split("-"))
    months: list[str] = []
    for _ in range(count):
        months.append(f"{year:04d}-{mon:02d}")
        mon -= 1
        if mon == 0:
            mon = 12
            year -= 1
    months.reverse()
    return months


def compute_summary(
    month_items: list[dict[str, Any]],
    trend_items: list[dict[str, Any]],
    month: str,
) -> dict[str, Any]:
    """Compute KPIs, daily/monthly series, category breakdown, and per-bank breakdown."""
    total_income = Decimal("0.00")
    total_expense = Decimal("0.00")

    expense_cat_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    expense_cat_counts: dict[str, int] = defaultdict(int)
    income_cat_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    income_cat_counts: dict[str, int] = defaultdict(int)

    expense_bank_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    expense_bank_counts: dict[str, int] = defaultdict(int)
    income_bank_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    income_bank_counts: dict[str, int] = defaultdict(int)

    daily_map: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"income": Decimal("0.00"), "expense": Decimal("0.00")}
    )

    for item in month_items:
        amt = Decimal(str(item["amount"]))
        day_key = item["tx_date"]
        bank_label = (item.get("bank") or "").strip() or UNSPECIFIED_BANK_LABEL
        if item["type"] == "income":
            total_income += amt
            income_cat_totals[item["category"]] += amt
            income_cat_counts[item["category"]] += 1
            income_bank_totals[bank_label] += amt
            income_bank_counts[bank_label] += 1
            daily_map[day_key]["income"] += amt
        else:
            total_expense += amt
            expense_cat_totals[item["category"]] += amt
            expense_cat_counts[item["category"]] += 1
            expense_bank_totals[bank_label] += amt
            expense_bank_counts[bank_label] += 1
            daily_map[day_key]["expense"] += amt

    net_balance = total_income - total_expense
    savings_rate = (
        float((net_balance / total_income) * Decimal("100"))
        if total_income > 0
        else 0.0
    )

    expense_categories = []
    for cat, total in sorted(expense_cat_totals.items(), key=lambda kv: kv[1], reverse=True):
        pct = float((total / total_expense) * Decimal("100")) if total_expense > 0 else 0.0
        expense_categories.append(
            {
                "category": cat,
                "type": "expense",
                "total": _to_float(total),
                "count": expense_cat_counts[cat],
                "pct": round(pct, 1),
            }
        )

    income_categories = []
    for cat, total in sorted(income_cat_totals.items(), key=lambda kv: kv[1], reverse=True):
        pct = float((total / total_income) * Decimal("100")) if total_income > 0 else 0.0
        income_categories.append(
            {
                "category": cat,
                "type": "income",
                "total": _to_float(total),
                "count": income_cat_counts[cat],
                "pct": round(pct, 1),
            }
        )

    expense_by_bank = []
    for bank_name, total in sorted(expense_bank_totals.items(), key=lambda kv: kv[1], reverse=True):
        pct = float((total / total_expense) * Decimal("100")) if total_expense > 0 else 0.0
        expense_by_bank.append(
            {
                "bank": bank_name,
                "total": _to_float(total),
                "count": expense_bank_counts[bank_name],
                "pct": round(pct, 1),
            }
        )

    income_by_bank = []
    for bank_name, total in sorted(income_bank_totals.items(), key=lambda kv: kv[1], reverse=True):
        pct = float((total / total_income) * Decimal("100")) if total_income > 0 else 0.0
        income_by_bank.append(
            {
                "bank": bank_name,
                "total": _to_float(total),
                "count": income_bank_counts[bank_name],
                "pct": round(pct, 1),
            }
        )

    by_day = []
    running_net = Decimal("0.00")
    for date_str in sorted(daily_map.keys()):
        inc = daily_map[date_str]["income"]
        exp = daily_map[date_str]["expense"]
        running_net += inc - exp
        by_day.append(
            {
                "date": date_str,
                "day": int(date_str.split("-")[2]),
                "income": _to_float(inc),
                "expense": _to_float(exp),
                "net": _to_float(inc - exp),
                "cumulative_net": _to_float(running_net),
            }
        )

    active_days = max(len({i["tx_date"] for i in month_items if i["type"] == "expense"}), 1)
    avg_daily_expense = _to_float(total_expense / Decimal(active_days)) if total_expense > 0 else 0.0

    months_window = _previous_months(month, 6)
    monthly_map: dict[str, dict[str, Decimal]] = {
        m: {"income": Decimal("0.00"), "expense": Decimal("0.00")} for m in months_window
    }
    for item in trend_items:
        m = item["month"]
        if m in monthly_map:
            amt = Decimal(str(item["amount"]))
            if item["type"] == "income":
                monthly_map[m]["income"] += amt
            else:
                monthly_map[m]["expense"] += amt

    by_month = [
        {
            "month": m,
            "income": _to_float(monthly_map[m]["income"]),
            "expense": _to_float(monthly_map[m]["expense"]),
            "net": _to_float(monthly_map[m]["income"] - monthly_map[m]["expense"]),
        }
        for m in months_window
    ]

    return {
        "month": month,
        "total_income": _to_float(total_income),
        "total_expense": _to_float(total_expense),
        "net_balance": _to_float(net_balance),
        "savings_rate": round(savings_rate, 1),
        "tx_count": len(month_items),
        "avg_daily_expense": avg_daily_expense,
        "expense_categories": expense_categories,
        "income_categories": income_categories,
        "expense_by_bank": expense_by_bank,
        "income_by_bank": income_by_bank,
        "by_day": by_day,
        "by_month": by_month,
    }


def compute_yearly_summary(year_items: list[dict[str, Any]], year: str) -> dict[str, Any]:
    """Compute full 12-month yearly summary, category breakdown, and bank breakdown."""
    total_income = Decimal("0.00")
    total_expense = Decimal("0.00")

    expense_cat_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    expense_cat_counts: dict[str, int] = defaultdict(int)
    expense_bank_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    expense_bank_counts: dict[str, int] = defaultdict(int)

    month_keys = [f"{year}-{m:02d}" for m in range(1, 13)]
    month_map: dict[str, dict[str, Any]] = {
        mk: {"income": Decimal("0.00"), "expense": Decimal("0.00"), "count": 0}
        for mk in month_keys
    }

    for item in year_items:
        amt = Decimal(str(item["amount"]))
        mk = item["month"]
        bank_label = (item.get("bank") or "").strip() or UNSPECIFIED_BANK_LABEL
        if mk in month_map:
            month_map[mk]["count"] += 1
        if item["type"] == "income":
            total_income += amt
            if mk in month_map:
                month_map[mk]["income"] += amt
        else:
            total_expense += amt
            if mk in month_map:
                month_map[mk]["expense"] += amt
            expense_cat_totals[item["category"]] += amt
            expense_cat_counts[item["category"]] += 1
            expense_bank_totals[bank_label] += amt
            expense_bank_counts[bank_label] += 1

    net_balance = total_income - total_expense
    savings_rate = (
        float((net_balance / total_income) * Decimal("100")) if total_income > 0 else 0.0
    )

    months = []
    active_expense_months = 0
    for mk in month_keys:
        inc = month_map[mk]["income"]
        exp = month_map[mk]["expense"]
        if exp > 0:
            active_expense_months += 1
        months.append(
            {
                "month": mk,
                "income": _to_float(inc),
                "expense": _to_float(exp),
                "net": _to_float(inc - exp),
                "tx_count": month_map[mk]["count"],
            }
        )

    avg_monthly_expense = (
        _to_float(total_expense / Decimal(max(active_expense_months, 1)))
        if total_expense > 0
        else 0.0
    )

    expense_categories = [
        {
            "category": cat,
            "type": "expense",
            "total": _to_float(total),
            "count": expense_cat_counts[cat],
            "pct": round(float((total / total_expense) * Decimal("100")), 1)
            if total_expense > 0
            else 0.0,
        }
        for cat, total in sorted(expense_cat_totals.items(), key=lambda kv: kv[1], reverse=True)
    ]

    expense_by_bank = [
        {
            "bank": b,
            "total": _to_float(total),
            "count": expense_bank_counts[b],
            "pct": round(float((total / total_expense) * Decimal("100")), 1)
            if total_expense > 0
            else 0.0,
        }
        for b, total in sorted(expense_bank_totals.items(), key=lambda kv: kv[1], reverse=True)
    ]

    return {
        "year": year,
        "total_income": _to_float(total_income),
        "total_expense": _to_float(total_expense),
        "net_balance": _to_float(net_balance),
        "savings_rate": round(savings_rate, 1),
        "tx_count": len(year_items),
        "avg_monthly_expense": avg_monthly_expense,
        "months": months,
        "expense_categories": expense_categories,
        "expense_by_bank": expense_by_bank,
    }


def compute_daily_summary(day_items: list[dict[str, Any]], date_str: str) -> dict[str, Any]:
    """Compute itemized daily details, totals, category breakdown, and bank breakdown."""
    summary = compute_summary(day_items, day_items, date_str[:7])
    # Sort daily timeline chronologically (earliest to latest or keep latest first; keep latest first for consistency)
    return {
        "date": date_str,
        "total_income": summary["total_income"],
        "total_expense": summary["total_expense"],
        "net_balance": summary["net_balance"],
        "tx_count": len(day_items),
        "expense_categories": summary["expense_categories"],
        "expense_by_bank": summary["expense_by_bank"],
        "items": day_items,
    }


class DynamoDBRepository:
    """Production repository backed by Amazon DynamoDB."""

    def __init__(self, table_name: str) -> None:
        import boto3  # type: ignore[import-untyped]
        from boto3.dynamodb.conditions import Key  # type: ignore[import-untyped]

        self._key = Key
        self._table = boto3.resource("dynamodb").Table(table_name)

    def upsert_ledger(self, ledger_id: str, display_name: str = "", updated_at: str | None = None) -> None:
        ts = updated_at or format_iso_bangkok()
        label = display_name.strip() or ("สมุดหลัก" if ledger_id == "default" else f"ผู้ใช้ {ledger_id[-6:]}")
        self._table.put_item(
            Item={
                "pk": LEDGER_META_PK,
                "sk": f"LEDGER#{ledger_id}",
                "ledger_id": ledger_id,
                "display_name": label,
                "updated_at": ts,
            }
        )

    def get_ledger(self, ledger_id: str) -> dict[str, str]:
        resp = self._table.get_item(
            Key={"pk": LEDGER_META_PK, "sk": f"LEDGER#{ledger_id}"}
        )
        item = resp.get("Item") or {}
        fallback = "สมุดหลัก" if ledger_id == "default" else f"ผู้ใช้ {ledger_id[-6:]}"
        return {
            "ledger_id": ledger_id,
            "display_name": str(item.get("display_name") or fallback),
            "updated_at": str(item.get("updated_at") or ""),
        }

    def list_ledgers(self) -> list[dict[str, str]]:
        resp = self._table.query(
            KeyConditionExpression=self._key("pk").eq(LEDGER_META_PK)
            & self._key("sk").begins_with("LEDGER#")
        )
        ledgers = [
            {
                "ledger_id": str(item.get("ledger_id", "")),
                "display_name": str(item.get("display_name", "")),
                "updated_at": str(item.get("updated_at", "")),
            }
            for item in resp.get("Items", [])
            if item.get("ledger_id")
        ]
        ledgers.sort(key=lambda x: x["updated_at"], reverse=True)
        return ledgers

    def get_user_settings(self, ledger_id: str) -> dict[str, Any]:
        resp = self._table.get_item(
            Key={"pk": f"LEDGER#{ledger_id}", "sk": SETTINGS_SK}
        )
        item = resp.get("Item")
        if not item:
            return default_user_settings()
        try:
            parsed = json.loads(str(item.get("settings_json") or "{}"))
            return sanitize_user_settings(parsed)
        except json.JSONDecodeError:
            return default_user_settings()

    def save_user_settings(self, ledger_id: str, settings: dict[str, Any]) -> dict[str, Any]:
        cleaned = sanitize_user_settings(settings)
        self._table.put_item(
            Item={
                "pk": f"LEDGER#{ledger_id}",
                "sk": SETTINGS_SK,
                "settings_json": json.dumps(cleaned, ensure_ascii=False),
                "updated_at": format_iso_bangkok(),
            }
        )
        return cleaned

    def find_by_ref_id(self, ledger_id: str, ref_id: str) -> dict[str, Any] | None:
        cleaned = (ref_id or "").strip()
        if not cleaned:
            return None
        resp = self._table.get_item(
            Key={"pk": f"LEDGER#{ledger_id}", "sk": f"REF#{cleaned}"}
        )
        item = resp.get("Item")
        if not item:
            return None
        return {
            "ref_id": cleaned,
            "tx_sk": str(item.get("tx_sk", "")),
            "description": str(item.get("description", "")),
            "bank": str(item.get("bank", "")),
            "amount": _to_float(item.get("amount", 0)),
            "tx_date": str(item.get("tx_date", "")),
        }

    def add_transaction(
        self,
        *,
        ledger_id: str,
        tx_type: str,
        category: str,
        description: str,
        amount: Decimal | float | str,
        bank: str = "",
        ref_id: str = "",
        raw_text: str = "",
        source: str = "line",
        user_id: str = "",
        user_name: str = "",
        chat_type: str = "personal",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        ts = created_at or format_iso_bangkok()
        tx_date = ts[:10]
        month = ts[:7]
        tx_id = uuid.uuid4().hex[:8]
        pk = f"LEDGER#{ledger_id}"
        sk = f"TX#{ts}#{tx_id}"
        amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"))
        clean_ref = (ref_id or "").strip()

        item = {
            "pk": pk,
            "sk": sk,
            "tx_id": tx_id,
            "type": tx_type,
            "category": category,
            "bank": (bank or "").strip(),
            "ref_id": clean_ref,
            "description": description,
            "amount": amt_dec,
            "raw_text": raw_text,
            "tx_date": tx_date,
            "month": month,
            "source": source,
            "user_id": user_id,
            "user_name": user_name,
            "chat_type": chat_type,
            "created_at": ts,
        }
        self._table.put_item(Item=item)
        if clean_ref:
            self._table.put_item(
                Item={
                    "pk": pk,
                    "sk": f"REF#{clean_ref}",
                    "tx_sk": sk,
                    "description": description,
                    "bank": item["bank"],
                    "amount": amt_dec,
                    "tx_date": tx_date,
                }
            )
        self.upsert_ledger(ledger_id, user_name, ts)
        return _normalize_item(item)

    def update_transaction(
        self,
        ledger_id: str,
        sk: str,
        *,
        tx_type: str,
        category: str,
        bank: str,
        description: str,
        amount: Decimal | float | str,
        tx_date: str | None = None,
    ) -> dict[str, Any] | None:
        pk = f"LEDGER#{ledger_id}"
        resp = self._table.get_item(Key={"pk": pk, "sk": sk})
        old = resp.get("Item")
        if not old:
            return None

        old_created = str(old["created_at"])
        new_date = (tx_date or "").strip() or str(old["tx_date"])
        time_suffix = old_created[10:] if len(old_created) > 10 else "T12:00:00+07:00"
        new_created = f"{new_date}{time_suffix}"
        new_sk = f"TX#{new_created}#{old['tx_id']}" if new_date != old["tx_date"] else sk
        amt_dec = Decimal(str(amount)).quantize(Decimal("0.01"))

        updated = {
            **old,
            "pk": pk,
            "sk": new_sk,
            "type": tx_type,
            "category": category,
            "bank": (bank or "").strip(),
            "description": description,
            "amount": amt_dec,
            "tx_date": new_date,
            "month": new_date[:7],
            "created_at": new_created,
        }
        self._table.put_item(Item=updated)
        if new_sk != sk:
            self._table.delete_item(Key={"pk": pk, "sk": sk})

        clean_ref = str(updated.get("ref_id") or "").strip()
        if clean_ref:
            self._table.put_item(
                Item={
                    "pk": pk,
                    "sk": f"REF#{clean_ref}",
                    "tx_sk": new_sk,
                    "description": description,
                    "bank": updated["bank"],
                    "amount": amt_dec,
                    "tx_date": new_date,
                }
            )
        return _normalize_item(updated)

    def list_by_prefix(self, ledger_id: str, date_prefix: str) -> list[dict[str, Any]]:
        pk = f"LEDGER#{ledger_id}"
        sk_prefix = f"TX#{date_prefix}"
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": self._key("pk").eq(pk) & self._key("sk").begins_with(sk_prefix),
            "ScanIndexForward": False,
        }
        while True:
            resp = self._table.query(**kwargs)
            items.extend(_normalize_item(x) for x in resp.get("Items", []))
            if "LastEvaluatedKey" not in resp:
                break
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        return items

    def list_range(self, ledger_id: str, start_month: str, end_month: str) -> list[dict[str, Any]]:
        pk = f"LEDGER#{ledger_id}"
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": self._key("pk").eq(pk)
            & self._key("sk").between(f"TX#{start_month}", f"TX#{end_month}~"),
            "ScanIndexForward": False,
        }
        while True:
            resp = self._table.query(**kwargs)
            items.extend(_normalize_item(x) for x in resp.get("Items", []))
            if "LastEvaluatedKey" not in resp:
                break
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        return items

    def delete_transaction(self, ledger_id: str, sk: str) -> dict[str, Any] | None:
        pk = f"LEDGER#{ledger_id}"
        resp = self._table.delete_item(
            Key={"pk": pk, "sk": sk},
            ReturnValues="ALL_OLD",
        )
        old = resp.get("Attributes")
        if not old:
            return None
        old_ref = str(old.get("ref_id") or "").strip()
        if old_ref:
            self._table.delete_item(Key={"pk": pk, "sk": f"REF#{old_ref}"})
        return _normalize_item(old)

    def delete_latest(self, ledger_id: str) -> dict[str, Any] | None:
        pk = f"LEDGER#{ledger_id}"
        resp = self._table.query(
            KeyConditionExpression=self._key("pk").eq(pk) & self._key("sk").begins_with("TX#"),
            ScanIndexForward=False,
            Limit=1,
        )
        items = resp.get("Items", [])
        if not items:
            return None
        return self.delete_transaction(ledger_id, items[0]["sk"])


class SQLiteRepository:
    """Local SQLite repository with identical interface to DynamoDBRepository."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                pk TEXT NOT NULL,
                sk TEXT NOT NULL,
                tx_id TEXT NOT NULL,
                type TEXT NOT NULL,
                category TEXT NOT NULL,
                bank TEXT NOT NULL DEFAULT '',
                ref_id TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                raw_text TEXT NOT NULL DEFAULT '',
                tx_date TEXT NOT NULL,
                month TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'line',
                user_id TEXT NOT NULL DEFAULT '',
                user_name TEXT NOT NULL DEFAULT '',
                chat_type TEXT NOT NULL DEFAULT 'personal',
                created_at TEXT NOT NULL,
                PRIMARY KEY (pk, sk)
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ledgers (
                ledger_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS slip_refs (
                pk TEXT NOT NULL,
                ref_id TEXT NOT NULL,
                tx_sk TEXT NOT NULL,
                description TEXT NOT NULL,
                bank TEXT NOT NULL DEFAULT '',
                amount REAL NOT NULL,
                tx_date TEXT NOT NULL,
                PRIMARY KEY (pk, ref_id)
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                ledger_id TEXT PRIMARY KEY,
                settings_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def upsert_ledger(self, ledger_id: str, display_name: str = "", updated_at: str | None = None) -> None:
        ts = updated_at or format_iso_bangkok()
        label = display_name.strip() or ("สมุดหลัก" if ledger_id == "default" else f"ผู้ใช้ {ledger_id[-6:]}")
        self._conn.execute(
            """
            INSERT INTO ledgers (ledger_id, display_name, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(ledger_id) DO UPDATE SET
                display_name = CASE WHEN excluded.display_name != '' THEN excluded.display_name ELSE ledgers.display_name END,
                updated_at = excluded.updated_at
            """,
            (ledger_id, label, ts),
        )
        self._conn.commit()

    def get_ledger(self, ledger_id: str) -> dict[str, str]:
        row = self._conn.execute(
            "SELECT ledger_id, display_name, updated_at FROM ledgers WHERE ledger_id = ?",
            (ledger_id,),
        ).fetchone()
        fallback = "สมุดหลัก" if ledger_id == "default" else f"ผู้ใช้ {ledger_id[-6:]}"
        if not row:
            return {"ledger_id": ledger_id, "display_name": fallback, "updated_at": ""}
        return dict(row)

    def list_ledgers(self) -> list[dict[str, str]]:
        rows = self._conn.execute(
            "SELECT ledger_id, display_name, updated_at FROM ledgers ORDER BY updated_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_user_settings(self, ledger_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT settings_json FROM user_settings WHERE ledger_id = ?",
            (ledger_id,),
        ).fetchone()
        if not row:
            return default_user_settings()
        try:
            return sanitize_user_settings(json.loads(row["settings_json"]))
        except json.JSONDecodeError:
            return default_user_settings()

    def save_user_settings(self, ledger_id: str, settings: dict[str, Any]) -> dict[str, Any]:
        cleaned = sanitize_user_settings(settings)
        self._conn.execute(
            """
            INSERT OR REPLACE INTO user_settings (ledger_id, settings_json, updated_at)
            VALUES (?, ?, ?)
            """,
            (ledger_id, json.dumps(cleaned, ensure_ascii=False), format_iso_bangkok()),
        )
        self._conn.commit()
        return cleaned

    def find_by_ref_id(self, ledger_id: str, ref_id: str) -> dict[str, Any] | None:
        cleaned = (ref_id or "").strip()
        if not cleaned:
            return None
        row = self._conn.execute(
            "SELECT * FROM slip_refs WHERE pk = ? AND ref_id = ?",
            (f"LEDGER#{ledger_id}", cleaned),
        ).fetchone()
        if not row:
            return None
        return {
            "ref_id": cleaned,
            "tx_sk": row["tx_sk"],
            "description": row["description"],
            "bank": row["bank"],
            "amount": _to_float(row["amount"]),
            "tx_date": row["tx_date"],
        }

    def add_transaction(
        self,
        *,
        ledger_id: str,
        tx_type: str,
        category: str,
        description: str,
        amount: Decimal | float | str,
        bank: str = "",
        ref_id: str = "",
        raw_text: str = "",
        source: str = "line",
        user_id: str = "",
        user_name: str = "",
        chat_type: str = "personal",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        ts = created_at or format_iso_bangkok()
        tx_date = ts[:10]
        month = ts[:7]
        tx_id = uuid.uuid4().hex[:8]
        pk = f"LEDGER#{ledger_id}"
        sk = f"TX#{ts}#{tx_id}"
        amt = _to_float(amount)
        clean_bank = (bank or "").strip()
        clean_ref = (ref_id or "").strip()

        self._conn.execute(
            """
            INSERT INTO transactions
            (pk, sk, tx_id, type, category, bank, ref_id, description, amount, raw_text, tx_date, month, source, user_id, user_name, chat_type, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (pk, sk, tx_id, tx_type, category, clean_bank, clean_ref, description, amt, raw_text, tx_date, month, source, user_id, user_name, chat_type, ts),
        )
        if clean_ref:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO slip_refs (pk, ref_id, tx_sk, description, bank, amount, tx_date)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (pk, clean_ref, sk, description, clean_bank, amt, tx_date),
            )
        self._conn.commit()
        self.upsert_ledger(ledger_id, user_name, ts)
        return _normalize_item(
            {
                "pk": pk,
                "sk": sk,
                "tx_id": tx_id,
                "type": tx_type,
                "category": category,
                "bank": clean_bank,
                "ref_id": clean_ref,
                "description": description,
                "amount": amt,
                "raw_text": raw_text,
                "tx_date": tx_date,
                "month": month,
                "source": source,
                "user_id": user_id,
                "user_name": user_name,
                "chat_type": chat_type,
                "created_at": ts,
            }
        )

    def update_transaction(
        self,
        ledger_id: str,
        sk: str,
        *,
        tx_type: str,
        category: str,
        bank: str,
        description: str,
        amount: Decimal | float | str,
        tx_date: str | None = None,
    ) -> dict[str, Any] | None:
        pk = f"LEDGER#{ledger_id}"
        row = self._conn.execute(
            "SELECT * FROM transactions WHERE pk = ? AND sk = ?",
            (pk, sk),
        ).fetchone()
        if not row:
            return None
        old = dict(row)
        old_created = old["created_at"]
        new_date = (tx_date or "").strip() or old["tx_date"]
        time_suffix = old_created[10:] if len(old_created) > 10 else "T12:00:00+07:00"
        new_created = f"{new_date}{time_suffix}"
        new_sk = f"TX#{new_created}#{old['tx_id']}" if new_date != old["tx_date"] else sk
        amt = _to_float(amount)
        clean_bank = (bank or "").strip()

        if new_sk != sk:
            self._conn.execute("DELETE FROM transactions WHERE pk = ? AND sk = ?", (pk, sk))
            self._conn.execute(
                """
                INSERT INTO transactions
                (pk, sk, tx_id, type, category, bank, ref_id, description, amount, raw_text, tx_date, month, source, user_id, user_name, chat_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, new_sk, old["tx_id"], tx_type, category, clean_bank, old["ref_id"],
                    description, amt, old["raw_text"], new_date, new_date[:7], old["source"],
                    old["user_id"], old["user_name"], old["chat_type"], new_created,
                ),
            )
        else:
            self._conn.execute(
                """
                UPDATE transactions
                SET type = ?, category = ?, bank = ?, description = ?, amount = ?
                WHERE pk = ? AND sk = ?
                """,
                (tx_type, category, clean_bank, description, amt, pk, sk),
            )

        if old.get("ref_id"):
            self._conn.execute(
                """
                INSERT OR REPLACE INTO slip_refs (pk, ref_id, tx_sk, description, bank, amount, tx_date)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (pk, old["ref_id"], new_sk, description, clean_bank, amt, new_date),
            )
        self._conn.commit()
        updated = {
            **old,
            "sk": new_sk,
            "type": tx_type,
            "category": category,
            "bank": clean_bank,
            "description": description,
            "amount": amt,
            "tx_date": new_date,
            "month": new_date[:7],
            "created_at": new_created,
        }
        return _normalize_item(updated)

    def list_by_prefix(self, ledger_id: str, date_prefix: str) -> list[dict[str, Any]]:
        pk = f"LEDGER#{ledger_id}"
        rows = self._conn.execute(
            """
            SELECT * FROM transactions
            WHERE pk = ? AND sk LIKE ?
            ORDER BY sk DESC
            """,
            (pk, f"TX#{date_prefix}%"),
        ).fetchall()
        return [_normalize_item(dict(r)) for r in rows]

    def list_range(self, ledger_id: str, start_month: str, end_month: str) -> list[dict[str, Any]]:
        pk = f"LEDGER#{ledger_id}"
        rows = self._conn.execute(
            """
            SELECT * FROM transactions
            WHERE pk = ? AND sk >= ? AND sk <= ?
            ORDER BY sk DESC
            """,
            (pk, f"TX#{start_month}", f"TX#{end_month}~"),
        ).fetchall()
        return [_normalize_item(dict(r)) for r in rows]

    def delete_transaction(self, ledger_id: str, sk: str) -> dict[str, Any] | None:
        pk = f"LEDGER#{ledger_id}"
        row = self._conn.execute(
            "SELECT * FROM transactions WHERE pk = ? AND sk = ?",
            (pk, sk),
        ).fetchone()
        if not row:
            return None
        old = dict(row)
        self._conn.execute("DELETE FROM transactions WHERE pk = ? AND sk = ?", (pk, sk))
        if old.get("ref_id"):
            self._conn.execute(
                "DELETE FROM slip_refs WHERE pk = ? AND ref_id = ?",
                (pk, old["ref_id"]),
            )
        self._conn.commit()
        return _normalize_item(old)

    def delete_latest(self, ledger_id: str) -> dict[str, Any] | None:
        pk = f"LEDGER#{ledger_id}"
        row = self._conn.execute(
            "SELECT * FROM transactions WHERE pk = ? ORDER BY sk DESC LIMIT 1",
            (pk,),
        ).fetchone()
        if not row:
            return None
        return self.delete_transaction(ledger_id, row["sk"])


_REPO_SINGLETON: DynamoDBRepository | SQLiteRepository | None = None


def get_repository() -> DynamoDBRepository | SQLiteRepository:
    global _REPO_SINGLETON
    if _REPO_SINGLETON is not None:
        return _REPO_SINGLETON

    if os.environ.get("USE_SQLITE") == "1":
        db_path = os.environ.get("SQLITE_DB_PATH", "/tmp/line_expenses.db")
        _REPO_SINGLETON = SQLiteRepository(db_path)
    else:
        table_name = os.environ.get("TABLE_NAME", "LineExpenseTransactions")
        _REPO_SINGLETON = DynamoDBRepository(table_name)
    return _REPO_SINGLETON


def set_repository(repo: DynamoDBRepository | SQLiteRepository | None) -> None:
    """Allow tests or local server to inject a repository instance."""
    global _REPO_SINGLETON
    _REPO_SINGLETON = repo
