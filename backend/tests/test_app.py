"""Unit and integration tests for parser, LINE webhook, and Dashboard API."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import unittest
from decimal import Decimal
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

import api_handler  # noqa: E402
import db  # noqa: E402
import line_client  # noqa: E402
import parser  # noqa: E402
import webhook_handler  # noqa: E402


class TestThaiParser(unittest.TestCase):
    def test_income_examples(self) -> None:
        cases = [
            ("#เงินเดือน 45000", "income", "เงินเดือนและรายได้", Decimal("45000.00")),
            ("#เงินฝาก 5,000", "income", "เงินออมและเงินฝาก", Decimal("5000.00")),
            ("#เงินเก็บ 3,500.50 บาท", "income", "เงินออมและเงินฝาก", Decimal("3500.50")),
            ("+ขายของมือสอง 850", "income", "เงินเดือนและรายได้", Decimal("850.00")),
        ]
        for text, expected_type, expected_cat, expected_amt in cases:
            with self.subTest(text=text):
                res = parser.parse_message(text)
                self.assertIsInstance(res, parser.ParsedTransaction)
                assert isinstance(res, parser.ParsedTransaction)
                self.assertEqual(res.tx_type, expected_type)
                self.assertEqual(res.category, expected_cat)
                self.assertEqual(res.amount, expected_amt)

    def test_expense_examples_from_user(self) -> None:
        cases = [
            ("#ค่าเตี๋ยว 60", "อาหาร", Decimal("60.00")),
            ("#ก๋วยเตี๋ยว 65", "อาหาร", Decimal("65.00")),
            ("#ข้าวเช้า 55 บาท", "อาหาร", Decimal("55.00")),
            ("#ข้าวเที่ยง 80", "อาหาร", Decimal("80.00")),
            ("#ค่าขนม 45", "เครื่องดื่มและขนม", Decimal("45.00")),
            ("#กาแฟ 70", "เครื่องดื่มและขนม", Decimal("70.00")),
            ("#ค่ากาแฟ 75.50", "เครื่องดื่มและขนม", Decimal("75.50")),
            ("#เค็ก 120", "เครื่องดื่มและขนม", Decimal("120.00")),
            ("#ค่าเค็ก 135", "เครื่องดื่มและขนม", Decimal("135.00")),
            ("#ค่าจอดรถ 40", "เดินทาง", Decimal("40.00")),
            ("#ค่าทางด่วน 50", "เดินทาง", Decimal("50.00")),
            ("#ให้เงินลูก 200", "ครอบครัว", Decimal("200.00")),
            (".กาแฟ65", "เครื่องดื่มและขนม", Decimal("65.00")),
            ("-เงินเก็บสำรองฉุกเฉิน 1000", "รายจ่ายทั่วไป", Decimal("1000.00")),
        ]
        for text, expected_cat, expected_amt in cases:
            with self.subTest(text=text):
                res = parser.parse_message(text)
                self.assertIsInstance(res, parser.ParsedTransaction)
                assert isinstance(res, parser.ParsedTransaction)
                self.assertEqual(res.tx_type, "expense")
                self.assertEqual(res.category, expected_cat)
                self.assertEqual(res.amount, expected_amt)

    def test_regular_chat_ignored(self) -> None:
        ignored = [
            "วันนี้กินก๋วยเตี๋ยว 60 บาท อร่อยมาก",
            "เงินเดือนออกแล้ว 45000",
            "#เที่ยวทะเลสนุกมาก",
            "สวัสดีครับ",
            "#",
            "#กาแฟ 0",
        ]
        for text in ignored:
            with self.subTest(text=text):
                self.assertIsNone(parser.parse_message(text))

    def test_commands(self) -> None:
        self.assertEqual(parser.parse_message("#สรุป").command, "summary_month")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("#สรุปวันนี้").command, "summary_today")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("#ลบ").command, "undo")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("#กราฟ").command, "web")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("/help").command, "help")  # type: ignore[union-attr]


class TestWebhookAndApi(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = db.SQLiteRepository(":memory:")
        db.set_repository(self.repo)
        os.environ["DASHBOARD_URL"] = "https://expense.nuengkrub.com"
        os.environ.pop("DASHBOARD_PIN", None)
        os.environ.pop("LINE_CHANNEL_SECRET", None)
        os.environ.pop("LINE_CHANNEL_ACCESS_TOKEN", None)

    def tearDown(self) -> None:
        db.set_repository(None)
        os.environ.pop("DASHBOARD_PIN", None)
        os.environ.pop("LINE_CHANNEL_SECRET", None)

    def test_webhook_signature_and_flow(self) -> None:
        secret = "test_line_secret_123"
        os.environ["LINE_CHANNEL_SECRET"] = secret

        body_dict = {
            "events": [
                {
                    "type": "message",
                    "replyToken": "dummy",
                    "source": {"type": "user", "userId": "U123"},
                    "message": {"type": "text", "text": "#ค่ากาแฟ 75"},
                },
                {
                    "type": "message",
                    "replyToken": "dummy",
                    "source": {"type": "user", "userId": "U123"},
                    "message": {"type": "text", "text": "คุยเล่นทั่วไป 100"},
                },
            ]
        }
        raw_body = json.dumps(body_dict, ensure_ascii=False)
        sig = base64.b64encode(
            hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).digest()
        ).decode("utf-8")

        # Invalid signature rejected
        bad_resp = webhook_handler.lambda_handler(
            {"headers": {"x-line-signature": "wrong"}, "body": raw_body}, None
        )
        self.assertEqual(bad_resp["statusCode"], 401)

        # Valid signature accepted
        ok_resp = webhook_handler.lambda_handler(
            {"headers": {"x-line-signature": sig}, "body": raw_body}, None
        )
        self.assertEqual(ok_resp["statusCode"], 200)

        month = db.now_bangkok().strftime("%Y-%m")
        items = self.repo.list_by_prefix("default", month)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["description"], "ค่ากาแฟ")
        self.assertEqual(items[0]["amount"], 75.0)

    def test_commands_undo_and_web(self) -> None:
        webhook_handler.process_text_message(text="#เงินเดือน 40000")
        webhook_handler.process_text_message(text="#ให้เงินลูก 200")

        web_res = webhook_handler.process_text_message(text="#กราฟ")
        self.assertIn("https://expense.nuengkrub.com", web_res["reply"])

        undo_res = webhook_handler.process_text_message(text="#ลบ")
        self.assertIn("ให้เงินลูก", undo_res["reply"])

        month = db.now_bangkok().strftime("%Y-%m")
        remaining = self.repo.list_by_prefix("default", month)
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["description"], "เงินเดือน")

    def test_api_crud_summary_export_and_pin(self) -> None:
        # Add via LINE-style message
        r1 = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "POST", "path": "/api/transactions"}},
                "body": json.dumps({"message": "#เงินเดือน 50000"}),
            },
            None,
        )
        self.assertEqual(r1["statusCode"], 201)

        # Add manual transaction
        month = db.now_bangkok().strftime("%Y-%m")
        r2 = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "POST", "path": "/api/transactions"}},
                "body": json.dumps(
                    {
                        "type": "expense",
                        "description": "ค่าทางด่วน",
                        "category": "เดินทาง",
                        "amount": 50,
                        "tx_date": f"{month}-10",
                    }
                ),
            },
            None,
        )
        self.assertEqual(r2["statusCode"], 201)
        created_sk = json.loads(r2["body"])["transaction"]["sk"]

        # Summary check
        s_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/summary"}},
                "queryStringParameters": {"month": month},
            },
            None,
        )
        self.assertEqual(s_resp["statusCode"], 200)
        summary = json.loads(s_resp["body"])
        self.assertEqual(summary["total_income"], 50000.0)
        self.assertEqual(summary["total_expense"], 50.0)
        self.assertEqual(summary["net_balance"], 49950.0)

        # CSV Export check (UTF-8 BOM + Thai headers)
        csv_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/export"}},
                "queryStringParameters": {"month": month},
            },
            None,
        )
        self.assertEqual(csv_resp["statusCode"], 200)
        self.assertTrue(csv_resp["body"].startswith("\ufeffวันที่,"))
        self.assertIn("ค่าทางด่วน", csv_resp["body"])

        # PIN enforcement check
        os.environ["DASHBOARD_PIN"] = "2569"
        unauth = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/transactions"}},
                "queryStringParameters": {"month": month},
            },
            None,
        )
        self.assertEqual(unauth["statusCode"], 401)

        # Delete with valid PIN
        del_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "DELETE", "path": "/api/transactions"}},
                "headers": {"X-Api-Key": "2569"},
                "queryStringParameters": {"sk": created_sk},
            },
            None,
        )
        self.assertEqual(del_resp["statusCode"], 200)


if __name__ == "__main__":
    unittest.main()
