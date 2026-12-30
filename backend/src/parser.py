"""Thai income/expense message parser for LINE Bot.

Parses prefixed messages such as:
  - "#เงินเดือน 45000"       -> income, เงินเดือนและรายได้, 45000
  - "#เงินเก็บ 5,000"        -> income, เงินออมและเงินฝาก, 5000
  - "#ค่าเตี๋ยว 60"           -> expense, อาหาร, 60
  - "#ข้าวเช้า 55 บาท"        -> expense, อาหาร, 55
  - "#กาแฟ 75.50"            -> expense, เครื่องดื่มและขนม, 75.50
  - "#เค็ก 120"              -> expense, เครื่องดื่มและขนม, 120
  - "#ค่าทางด่วน 50"         -> expense, เดินทาง, 50
  - "#ให้เงินลูก 200"         -> expense, ครอบครัว, 200
  - "+ขายของ 850"            -> explicit income override
  - "-ซื้อของใช้ 320"         -> explicit expense override
  - "#สรุป" / "#สรุปวันนี้" / "#ลบ" / "#เว็บ" / "#วิธีใช้" -> commands
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

TxType = Literal["income", "expense"]

DEFAULT_PREFIXES = ("#", ".", "/", "+", "-")

# Commands recognized after a valid prefix
COMMAND_MAP: dict[str, str] = {
    "สรุป": "summary_month",
    "สรุปเดือนนี้": "summary_month",
    "สรุปเดือน": "summary_month",
    "เดือนนี้": "summary_month",
    "summary": "summary_month",
    "สรุปวันนี้": "summary_today",
    "วันนี้": "summary_today",
    "today": "summary_today",
    "ลบ": "undo",
    "ลบล่าสุด": "undo",
    "ยกเลิก": "undo",
    "undo": "undo",
    "เว็บ": "web",
    "กราฟ": "web",
    "ดูกราฟ": "web",
    "เปิดกราฟ": "web",
    "ตาราง": "web",
    "dashboard": "web",
    "web": "web",
    "วิธีใช้": "help",
    "ช่วยเหลือ": "help",
    "help": "help",
}

# Income keywords (matched anywhere in description unless overridden by "-")
INCOME_KEYWORDS: tuple[str, ...] = (
    "เงินเดือน",
    "เงินฝาก",
    "เงินเก็บ",
    "โบนัส",
    "รายรับ",
    "ได้เงิน",
    "รับเงิน",
    "ดอกเบี้ย",
    "ปันผล",
    "คืนเงิน",
    "ขายของ",
    "ค่าคอม",
    "รายได้",
    "เข้าบัญชี",
    "ถูกรางวัล",
    "เงินออม",
)

# Explicit expense keywords (in addition to any phrase starting with "ค่า")
EXPENSE_KEYWORDS: tuple[str, ...] = (
    "ก๋วยเตี๋ยว",
    "เตี๋ยว",
    "ข้าวเช้า",
    "ข้าวเที่ยง",
    "ข้าวเย็น",
    "ข้าวกลางวัน",
    "ข้าว",
    "ขนม",
    "กาแฟ",
    "ชานม",
    "ชาไข่มุก",
    "ชา",
    "เค็ก",
    "เค้ก",
    "เบเกอรี่",
    "จอดรถ",
    "ทางด่วน",
    "ให้เงินลูก",
    "ให้เงิน",
    "น้ำมัน",
    "ซื้อ",
    "จ่าย",
    "เติมเงิน",
    "เซเว่น",
    "7-11",
    "grab",
    "lineman",
    "shopee",
    "lazada",
    "บิล",
)

# Ordered category rules: (category_name, keywords)
INCOME_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("เงินออมและเงินฝาก", ("เงินฝาก", "เงินเก็บ", "เงินออม", "ดอกเบี้ย", "ปันผล")),
    ("เงินเดือนและรายได้", ("เงินเดือน", "โบนัส", "ค่าคอม", "รายได้", "ขายของ")),
    ("รายรับอื่นๆ", ()),
)

EXPENSE_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "อาหาร",
        (
            "ก๋วยเตี๋ยว",
            "เตี๋ยว",
            "ข้าวเช้า",
            "ข้าวเที่ยง",
            "ข้าวเย็น",
            "ข้าวกลางวัน",
            "ข้าว",
            "อาหาร",
            "หมูกระทะ",
            "ชาบู",
            "ส้มตำ",
            "ไก่ทอด",
            "ก๋วยจั๊บ",
            "ราเมง",
            "ซูชิ",
            "กับข้าว",
            "มื้อเช้า",
            "มื้อเที่ยง",
            "มื้อเย็น",
        ),
    ),
    (
        "เครื่องดื่มและขนม",
        (
            "กาแฟ",
            "เค็ก",
            "เค้ก",
            "ขนม",
            "ชานม",
            "ชาไข่มุก",
            "ชา",
            "น้ำปั่น",
            "ไอติม",
            "ไอศกรีม",
            "เบเกอรี่",
            "ของหวาน",
            "น้ำอัดลม",
            "น้ำดื่ม",
        ),
    ),
    (
        "เดินทาง",
        (
            "จอดรถ",
            "ทางด่วน",
            "น้ำมัน",
            "แก๊ส",
            "รถไฟฟ้า",
            "bts",
            "mrt",
            "แท็กซี่",
            "วิน",
            "grab",
            "bolt",
            "ตั๋ว",
            "เดินทาง",
            "ล้างรถ",
            "ซ่อมรถ",
        ),
    ),
    (
        "ครอบครัว",
        (
            "ให้เงินลูก",
            "ให้เงินแม่",
            "ให้เงินพ่อ",
            "ให้เงิน",
            "ค่าเทอม",
            "ลูก",
            "โรงเรียน",
            "ของเล่น",
            "ครอบครัว",
        ),
    ),
    (
        "บิลและที่อยู่อาศัย",
        (
            "ค่าไฟ",
            "ค่าน้ำ",
            "ค่าเน็ต",
            "ค่าโทรศัพท์",
            "ค่ามือถือ",
            "ค่าบ้าน",
            "ค่าเช่า",
            "ค่าส่วนกลาง",
            "ประกัน",
            "ผ่อน",
        ),
    ),
    (
        "สุขภาพ",
        (
            "หมอ",
            "ยา",
            "โรงพยาบาล",
            "คลินิก",
            "ทำฟัน",
            "วิตามิน",
        ),
    ),
    (
        "ช้อปปิ้ง",
        (
            "shopee",
            "lazada",
            "เสื้อ",
            "กางเกง",
            "รองเท้า",
            "ของใช้",
            "เซเว่น",
            "7-11",
            "บิ๊กซี",
            "โลตัส",
            "แม็คโคร",
        ),
    ),
    ("รายจ่ายทั่วไป", ()),
)

# Matches trailing number with optional commas, decimals, and Thai currency suffix.
# Requires either whitespace or a non-digit character before the amount so phone numbers do not split.
AMOUNT_TAIL_RE = re.compile(
    r"^(?P<desc>.+?)(?:\s+|(?<=[^\d\s]))(?P<amount>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d{1,2})?\s*(?:บาท|บ\.|฿|thb)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedTransaction:
    kind: Literal["transaction"]
    tx_type: TxType
    category: str
    description: str
    amount: Decimal
    raw_text: str


@dataclass(frozen=True)
class ParsedCommand:
    kind: Literal["command"]
    command: str
    argument: str
    raw_text: str


ParseResult = ParsedTransaction | ParsedCommand | None


def get_configured_prefixes() -> tuple[str, ...]:
    raw = os.environ.get("MESSAGE_PREFIXES", "").strip()
    if not raw:
        return DEFAULT_PREFIXES
    prefixes = tuple(p.strip() for p in raw.split(",") if p.strip())
    return prefixes or DEFAULT_PREFIXES


def _classify_category(tx_type: TxType, description: str) -> str:
    lowered = description.lower()
    rules = INCOME_CATEGORY_RULES if tx_type == "income" else EXPENSE_CATEGORY_RULES
    for category, keywords in rules:
        if not keywords:
            return category
        if any(kw in lowered for kw in keywords):
            return category
    return "รายรับอื่นๆ" if tx_type == "income" else "รายจ่ายทั่วไป"


def _classify_tx_type(prefix: str, description: str) -> TxType:
    if prefix == "+":
        return "income"
    if prefix == "-":
        return "expense"

    lowered = description.lower()

    # Check income keywords first (e.g., "เงินเดือน", "เงินฝาก", "เงินเก็บ")
    # Exception: "ให้เงินลูก" / "ให้เงิน" is an expense even though it contains "เงิน"
    if any(kw in lowered for kw in INCOME_KEYWORDS):
        return "income"

    # Phrases starting with "ค่า..." (except "ค่าคอม" already caught above) are expenses
    if description.startswith("ค่า"):
        return "expense"

    if any(kw in lowered for kw in EXPENSE_KEYWORDS):
        return "expense"

    # Sensible default for daily tracking: expense
    return "expense"


def _has_meaningful_text(description: str) -> bool:
    if "7-11" in description:
        return True
    return any(ch.isalpha() for ch in description)


def parse_message(
    text: str,
    prefixes: tuple[str, ...] | None = None,
    *,
    require_prefix: bool = True,
) -> ParseResult:
    """Parse a raw LINE text message.

    Args:
        text: Raw message text from LINE or web quick-entry.
        prefixes: Optional tuple of prefix strings (default: #, ., /, +, -).
        require_prefix: When True (group chats), messages without a prefix are ignored.
                        When False (1-on-1 personal chat with bot), prefix is optional.

    Returns:
        - ParsedCommand for recognized commands (e.g. "สรุป", "#ลบ", "เปิดกราฟ")
        - ParsedTransaction for valid income/expense records
        - None for normal chat messages that should be ignored
    """
    if not text:
        return None

    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return None

    active_prefixes = prefixes or get_configured_prefixes()
    matched_prefix = next((p for p in active_prefixes if cleaned.startswith(p)), None)
    if matched_prefix:
        body = cleaned[len(matched_prefix) :].strip()
    elif not require_prefix:
        matched_prefix = ""
        body = cleaned
    else:
        return None

    if not body:
        return None

    # 1. Check commands (exact match or command + space + argument, e.g., "สรุป 2026-12")
    parts = body.split(" ", 1)
    cmd_key = parts[0].lower()
    if cmd_key in COMMAND_MAP:
        return ParsedCommand(
            kind="command",
            command=COMMAND_MAP[cmd_key],
            argument=parts[1].strip() if len(parts) > 1 else "",
            raw_text=cleaned,
        )

    # 2. Match description + trailing amount
    match = AMOUNT_TAIL_RE.match(body)
    if not match:
        return None

    description = match.group("desc").strip(" :-=")
    if not description or not _has_meaningful_text(description):
        return None

    amount_str = match.group("amount").replace(",", "") + (match.group("dec") or "")
    try:
        amount = Decimal(amount_str).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None

    if amount <= 0:
        return None

    tx_type = _classify_tx_type(matched_prefix, description)
    category = _classify_category(tx_type, description)

    return ParsedTransaction(
        kind="transaction",
        tx_type=tx_type,
        category=category,
        description=description,
        amount=amount,
        raw_text=cleaned,
    )


def format_currency(amount: Decimal | float | int) -> str:
    value = Decimal(str(amount)).quantize(Decimal("0.01"))
    if value == value.to_integral_value():
        return f"{int(value):,}"
    return f"{value:,.2f}"
