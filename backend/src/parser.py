"""Thai income/expense message parser for LINE Bot (with optional bank tagging).

Parses messages such as:
  - "ค่าขนม 50"                 -> expense, เครื่องดื่มและขนม, 50
  - "ค่ากาแฟ 75 kbank"          -> expense, เครื่องดื่มและขนม, 75, bank="กสิกรไทย (KBANK)"
  - "#ค่าทางด่วน 50 scb"        -> expense, เดินทาง, 50, bank="ไทยพาณิชย์ (SCB)"
  - "เงินเดือน 45000"            -> income, เงินเดือนและรายได้, 45000
  - "+ขายของ 850"               -> explicit income override
  - "-ซื้อของใช้ 320"            -> explicit expense override
  - "สรุป" / "สรุปวันนี้" / "สรุปธนาคาร" / "ลบล่าสุด" / "เปิดกราฟ" -> commands
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

TxType = Literal["income", "expense"]

DEFAULT_PREFIXES = ("#", ".", "/", "+", "-")

# Commands recognized (with prefix in group chats, optional prefix in 1-on-1 chat)
COMMAND_MAP: dict[str, str] = {
    "สรุป": "summary_month",
    "สรุปเดือนนี้": "summary_month",
    "สรุปเดือน": "summary_month",
    "เดือนนี้": "summary_month",
    "summary": "summary_month",
    "สรุปวันนี้": "summary_today",
    "วันนี้": "summary_today",
    "today": "summary_today",
    "สรุปธนาคาร": "summary_banks",
    "ธนาคาร": "summary_banks",
    "ยอดธนาคาร": "summary_banks",
    "bank": "summary_banks",
    "banks": "summary_banks",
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

# Canonical Thai bank names mapped from common aliases / codes / app names
BANK_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("กสิกรไทย (KBANK)", ("kbank", "k-bank", "kplus", "k plus", "k+", "กสิกรไทย", "กสิกร", "kasikorn", "make by kbank", "004")),
    ("ไทยพาณิชย์ (SCB)", ("scb", "scbeasy", "scb easy", "ไทยพาณิชย์", "siam commercial", "014")),
    ("กรุงไทย (KTB)", ("ktb", "krungthai", "krungthai next", "กรุงไทย", "เป๋าตัง", "paotang", "006")),
    ("กรุงเทพ (BBL)", ("bbl", "bangkok bank", "bualuang", "บัวหลวง", "กรุงเทพ", "002")),
    ("กรุงศรี (BAY)", ("bay", "krungsri", "kma", "กรุงศรีอยุธยา", "กรุงศรี", "025")),
    ("ทีทีบี (ttb)", ("ttb", "tmb", "ttb touch", "ทหารไทย", "ธนชาต", "ทีทีบี", "011")),
    ("ออมสิน (GSB)", ("gsb", "mymo", "ออมสิน", "government savings", "030")),
    ("ยูโอบี (UOB)", ("uob", "ยูโอบี", "tmrw", "024")),
    ("ธ.ก.ส. (BAAC)", ("baac", "ธกส", "ธ.ก.ส.", "เพื่อการเกษตร", "034")),
    ("เกียรตินาคิน (KKP)", ("kkp", "kiatnakin", "เกียรตินาคิน", "069")),
    ("ซีไอเอ็มบี (CIMB)", ("cimb", "ซีไอเอ็มบี", "022")),
    ("แลนด์ แอนด์ เฮ้าส์ (LH)", ("lhbank", "lh bank", "แลนด์ แอนด์ เฮ้าส์", "073")),
    ("TrueMoney", ("truemoney", "true money", "ทรูมันนี่", "วอลเล็ต", "wallet", "tmn")),
    ("พร้อมเพย์ (PromptPay)", ("promptpay", "พร้อมเพย์")),
    ("เงินสด", ("cash", "เงินสด")),
)

# Short suffix tokens users can type after an amount, e.g. "ค่ากาแฟ 75 kbank"
TRAILING_BANK_TOKENS: tuple[str, ...] = (
    "kbank",
    "kplus",
    "k+",
    "กสิกรไทย",
    "กสิกร",
    "scb",
    "ไทยพาณิชย์",
    "ktb",
    "กรุงไทย",
    "เป๋าตัง",
    "bbl",
    "กรุงเทพ",
    "บัวหลวง",
    "bay",
    "krungsri",
    "kma",
    "กรุงศรี",
    "ttb",
    "tmb",
    "ทีทีบี",
    "gsb",
    "mymo",
    "ออมสิน",
    "uob",
    "ยูโอบี",
    "baac",
    "ธกส",
    "ธ.ก.ส.",
    "kkp",
    "cimb",
    "truemoney",
    "ทรูมันนี่",
    "wallet",
    "วอลเล็ต",
    "cash",
    "เงินสด",
)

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
            "mk",
            "kfc",
            "mcdonald",
            "sizzler",
            "pizza",
        ),
    ),
    (
        "เครื่องดื่มและขนม",
        (
            "กาแฟ",
            "amazon",
            "อเมซอน",
            "starbucks",
            "สตาร์บัค",
            "อินทนิล",
            "พันธุ์ไทย",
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
            "easy pass",
            "m-flow",
            "น้ำมัน",
            "ปตท",
            "ptt",
            "บางจาก",
            "shell",
            "caltex",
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
            "การไฟฟ้า",
            "mea",
            "pea",
            "ค่าน้ำ",
            "การประปา",
            "ค่าเน็ต",
            "ais",
            "true",
            "dtac",
            "3bb",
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
            "boots",
            "watsons",
        ),
    ),
    (
        "ช้อปปิ้ง",
        (
            "shopee",
            "lazada",
            "tiktok",
            "เสื้อ",
            "กางเกง",
            "รองเท้า",
            "ของใช้",
            "เซเว่น",
            "7-11",
            "cp all",
            "ซีพี ออลล์",
            "บิ๊กซี",
            "big c",
            "โลตัส",
            "lotus",
            "แม็คโคร",
            "makro",
            "tops",
            "central",
        ),
    ),
    ("รายจ่ายทั่วไป", ()),
)

VALID_CATEGORIES: set[str] = {
    *(cat for cat, _ in INCOME_CATEGORY_RULES),
    *(cat for cat, _ in EXPENSE_CATEGORY_RULES),
}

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
    bank: str = ""


@dataclass(frozen=True)
class ParsedCommand:
    kind: Literal["command"]
    command: str
    argument: str
    raw_text: str


ParseResult = ParsedTransaction | ParsedCommand | None


def normalize_bank(raw_bank: str) -> str:
    """Normalize Thai/English bank names or codes into a consistent display label."""
    cleaned = " ".join((raw_bank or "").strip().split())
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    for canonical, aliases in BANK_RULES:
        if lowered == canonical.lower() or any(alias in lowered for alias in aliases):
            return canonical
    # Return trimmed original bank name if unrecognized but non-empty (e.g. a smaller bank)
    if lowered in ("unknown", "none", "null", "n/a", "-", "ไม่ทราบ", "ไม่ระบุ"):
        return ""
    return cleaned[:40]


def _extract_trailing_bank(body: str) -> tuple[str, str]:
    """Strip an optional trailing bank token after the amount, e.g. 'ค่ากาแฟ 75 kbank'."""
    parts = body.rsplit(" ", 1)
    if len(parts) != 2:
        return body, ""
    head, tail = parts[0].strip(), parts[1].strip()
    if tail.lower() in TRAILING_BANK_TOKENS:
        bank = normalize_bank(tail)
        if bank:
            return head, bank
    return body, ""


def get_configured_prefixes() -> tuple[str, ...]:
    raw = os.environ.get("MESSAGE_PREFIXES", "").strip()
    if not raw:
        return DEFAULT_PREFIXES
    prefixes = tuple(p.strip() for p in raw.split(",") if p.strip())
    return prefixes or DEFAULT_PREFIXES


def classify_category(tx_type: TxType, description: str, suggested: str = "") -> str:
    """Classify category using keyword rules first, falling back to AI suggestion or default."""
    lowered = (description or "").lower()
    rules = INCOME_CATEGORY_RULES if tx_type == "income" else EXPENSE_CATEGORY_RULES
    for category, keywords in rules:
        if not keywords:
            break
        if any(kw in lowered for kw in keywords):
            return category

    if suggested and suggested in VALID_CATEGORIES:
        return suggested
    return "รายรับอื่นๆ" if tx_type == "income" else "รายจ่ายทั่วไป"


def _classify_tx_type(prefix: str, description: str) -> TxType:
    if prefix == "+":
        return "income"
    if prefix == "-":
        return "expense"

    lowered = description.lower()
    if any(kw in lowered for kw in INCOME_KEYWORDS):
        return "income"
    if description.startswith("ค่า"):
        return "expense"
    if any(kw in lowered for kw in EXPENSE_KEYWORDS):
        return "expense"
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
    """Parse a raw LINE text message (with optional trailing bank tag)."""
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

    # 1. Check commands (exact match or command + space + argument)
    parts = body.split(" ", 1)
    cmd_key = parts[0].lower()
    if cmd_key in COMMAND_MAP:
        return ParsedCommand(
            kind="command",
            command=COMMAND_MAP[cmd_key],
            argument=parts[1].strip() if len(parts) > 1 else "",
            raw_text=cleaned,
        )

    # 2. Extract optional trailing bank tag (e.g., "ค่ากาแฟ 75 kbank")
    body_without_bank, bank = _extract_trailing_bank(body)

    # 3. Match description + trailing amount
    match = AMOUNT_TAIL_RE.match(body_without_bank)
    if not match and bank:
        # Retry with full body in case the trailing token was part of the description
        match = AMOUNT_TAIL_RE.match(body)
        bank = ""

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
    category = classify_category(tx_type, description)

    return ParsedTransaction(
        kind="transaction",
        tx_type=tx_type,
        category=category,
        description=description,
        amount=amount,
        raw_text=cleaned,
        bank=bank,
    )


def format_currency(amount: Decimal | float | int) -> str:
    value = Decimal(str(amount)).quantize(Decimal("0.01"))
    if value == value.to_integral_value():
        return f"{int(value):,}"
    return f"{value:,.2f}"
