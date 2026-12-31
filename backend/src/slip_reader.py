"""Thai bank transfer slip reader powered by Gemini Vision API (stdlib only).

Reads Thai bank transfer slips (K PLUS, SCB EASY, Krungthai NEXT, BBL, Krungsri KMA,
ttb touch, GSB MyMo, TrueMoney, etc.) and extracts:
  - is_slip (filters out non-slip photos)
  - bank (source/paying bank normalized to canonical Thai label)
  - amount (Decimal)
  - tx_type ("expense" or "income")
  - description (memo or recipient/merchant name)
  - category (auto-classified Thai category)
  - tx_datetime (Bangkok ISO 8601, converting Buddhist Era years >= 2500 automatically)
  - ref_id (transaction reference ID for duplicate slip prevention)
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from config import get_setting
from parser import TxType, classify_category, normalize_bank

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
FALLBACK_GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-flash-latest")
GEMINI_API_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

SLIP_PROMPT = """คุณคือผู้เชี่ยวชาญอ่านสลิปโอนเงินธนาคารของประเทศไทย
วิเคราะห์รูปภาพนี้และตอบกลับเป็น JSON Object เพียงอย่างเดียวตามโครงสร้างด้านล่าง:

{
  "is_slip": true หรือ false,
  "type": "expense" หรือ "income",
  "bank": "ชื่อหรือรหัสธนาคารต้นทางที่เป็นผู้โอนเงินออก เช่น KBANK, SCB, KTB, BBL, BAY, TTB, GSB, UOB, BAAC, TrueMoney (ถ้าดูจากโลโก้หรือหัวสลิปออกให้ระบุชัดเจน)",
  "amount": ตัวเลขจำนวนเงินเป็นทศนิยม เช่น 185.50 (ไม่ต้องใส่ลูกน้ำหรือคำว่าบาท),
  "recipient": "ชื่อผู้รับเงิน หรือชื่อร้านค้า/บริการที่โอนไป (สั้น กระชับ)",
  "memo": "บันทึกช่วยจำ หรือหมายเหตุบนสลิป (ถ้าไม่มีให้ใส่ค่าว่าง \"\")",
  "tx_date": "วันที่โอนในรูปแบบ YYYY-MM-DD โดยแปลงเป็นปี ค.ศ. เสมอ (เช่น 30 ธ.ค. 69 หรือ 2569 -> 2026-12-30; ถ้าไม่เห็นใส่ \"\")",
  "tx_time": "เวลาโอนในรูปแบบ HH:MM เช่น 14:25 (ถ้าไม่เห็นใส่ \"\")",
  "ref_id": "รหัสอ้างอิง/เลขที่รายการบนสลิป (ถ้าไม่เห็นใส่ \"\")",
  "category": "เลือก 1 หมวดที่เหมาะที่สุดจาก: อาหาร, เครื่องดื่มและขนม, เดินทาง, ครอบครัว, บิลและที่อยู่อาศัย, สุขภาพ, ช้อปปิ้ง, รายจ่ายทั่วไป, เงินเดือนและรายได้, เงินออมและเงินฝาก, รายรับอื่นๆ"
}

กฎสำคัญ:
- ถ้ารูปไม่ใช่สลิปโอนเงิน/ใบเสร็จจ่ายเงิน (เช่น รูปอาหาร รูปคน รูปวิว) ให้ตอบ {"is_slip": false}
- สลิปโอนเงินออกทั่วไปให้ type เป็น "expense" เสมอ ยกเว้นระบุชัดเจนว่าเป็นรายการ "เงินเข้า/รับเงิน" จึงค่อยเป็น "income"
- แปลงปี พ.ศ. เป็น ค.ศ. เสมอ (พ.ศ. - 543 = ค.ศ.)
- ตอบเฉพาะ JSON ห้ามมีข้อความอื่นประกอบ"""

DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")


@dataclass(frozen=True)
class ParsedSlip:
    is_slip: bool
    tx_type: TxType = "expense"
    bank: str = ""
    amount: Decimal = Decimal("0.00")
    description: str = ""
    category: str = "รายจ่ายทั่วไป"
    tx_datetime: str | None = None
    ref_id: str = ""
    recipient: str = ""
    memo: str = ""


def _normalize_slip_datetime(date_str: str, time_str: str) -> str | None:
    d_match = DATE_RE.match((date_str or "").strip())
    if not d_match:
        return None
    year, month, day = int(d_match.group(1)), int(d_match.group(2)), int(d_match.group(3))
    # Convert Thai Buddhist Era year if model returned e.g. 2569 instead of 2026
    if year >= 2400:
        year -= 543
    if not (2000 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31):
        return None

    hh, mm, ss = 12, 0, 0
    t_match = TIME_RE.match((time_str or "").strip())
    if t_match:
        h_val, m_val = int(t_match.group(1)), int(t_match.group(2))
        s_val = int(t_match.group(3)) if t_match.group(3) else 0
        if 0 <= h_val <= 23 and 0 <= m_val <= 59 and 0 <= s_val <= 59:
            hh, mm, ss = h_val, m_val, s_val

    return f"{year:04d}-{month:02d}-{day:02d}T{hh:02d}:{mm:02d}:{ss:02d}+07:00"


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            return {}
        try:
            data = json.loads(match.group(0))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}


def parse_slip_payload(data: dict[str, Any]) -> ParsedSlip:
    """Validate and normalize structured JSON returned by Gemini Vision."""
    if not data or not data.get("is_slip"):
        return ParsedSlip(is_slip=False)

    raw_amount = str(data.get("amount", "")).replace(",", "").strip()
    try:
        amount = Decimal(raw_amount).quantize(Decimal("0.01"))
    except InvalidOperation:
        return ParsedSlip(is_slip=False)

    if amount <= 0:
        return ParsedSlip(is_slip=False)

    tx_type: TxType = "income" if str(data.get("type", "")).lower() == "income" else "expense"
    bank = normalize_bank(str(data.get("bank") or ""))
    recipient = " ".join(str(data.get("recipient") or "").split())[:80]
    memo = " ".join(str(data.get("memo") or "").split())[:80]

    if memo and recipient and memo.lower() not in recipient.lower():
        description = f"{memo} ({recipient})"
    elif memo:
        description = memo
    elif recipient:
        description = recipient
    elif bank:
        description = f"โอนผ่าน {bank}"
    else:
        description = "สลิปโอนเงิน"

    suggested_cat = str(data.get("category") or "").strip()
    category = classify_category(tx_type, f"{memo} {recipient}", suggested=suggested_cat)

    tx_datetime = _normalize_slip_datetime(
        str(data.get("tx_date") or ""),
        str(data.get("tx_time") or ""),
    )
    ref_id = re.sub(r"\s+", "", str(data.get("ref_id") or "").strip())[:64]

    return ParsedSlip(
        is_slip=True,
        tx_type=tx_type,
        bank=bank,
        amount=amount,
        description=description[:100],
        category=category,
        tx_datetime=tx_datetime,
        ref_id=ref_id,
        recipient=recipient,
        memo=memo,
    )


def read_slip_image(
    image_bytes: bytes,
    mime_type: str,
    api_key: str,
    *,
    model: str | None = None,
) -> ParsedSlip:
    """Call Gemini Vision API to parse a Thai bank transfer slip image."""
    if not image_bytes or not api_key:
        raise ValueError("Missing image bytes or Gemini API key")

    primary_model = (model or get_setting("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)).strip()
    models_to_try = [primary_model]
    for fb in FALLBACK_GEMINI_MODELS:
        if fb not in models_to_try:
            models_to_try.append(fb)

    safe_mime = mime_type if mime_type.startswith("image/") else "image/jpeg"

    body = {
        "contents": [
            {
                "parts": [
                    {"text": SLIP_PROMPT},
                    {
                        "inline_data": {
                            "mime_type": safe_mime,
                            "data": base64.b64encode(image_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    encoded_body = json.dumps(body, ensure_ascii=False).encode("utf-8")

    raw: dict[str, Any] = {}
    last_error: Exception | None = None
    for candidate_model in models_to_try:
        url = GEMINI_API_TEMPLATE.format(model=candidate_model)
        req = urllib.request.Request(
            url,
            data=encoded_body,
            method="POST",
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "x-goog-api-key": api_key,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
                last_error = None
                break
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            last_error = RuntimeError(
                f"Gemini Vision API failed ({exc.code}, model={candidate_model}): {err_body[:300]}"
            )
            # Only retry another model when the model ID itself is unavailable (404)
            if exc.code == 404:
                continue
            raise last_error from exc

    if last_error is not None:
        raise last_error

    candidates = raw.get("candidates") or []
    if not candidates:
        return ParsedSlip(is_slip=False)

    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    text_out = "".join(str(p.get("text") or "") for p in parts)
    parsed_json = _extract_json_object(text_out)
    return parse_slip_payload(parsed_json)
