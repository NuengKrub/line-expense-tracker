"""Unit and integration tests for parser, LINE webhook, group isolation, Quick Reply, and Dashboard API."""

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
                res = parser.parse_message(text, require_prefix=True)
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
            ("#ค่าน้ำชา 35", "เครื่องดื่มและขนม", Decimal("35.00")),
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
                res = parser.parse_message(text, require_prefix=True)
                self.assertIsInstance(res, parser.ParsedTransaction)
                assert isinstance(res, parser.ParsedTransaction)
                self.assertEqual(res.tx_type, "expense")
                self.assertEqual(res.category, expected_cat)
                self.assertEqual(res.amount, expected_amt)

    def test_personal_chat_without_prefix(self) -> None:
        res1 = parser.parse_message("ค่าขนม 50", require_prefix=False)
        self.assertIsInstance(res1, parser.ParsedTransaction)
        assert isinstance(res1, parser.ParsedTransaction)
        self.assertEqual(res1.tx_type, "expense")
        self.assertEqual(res1.category, "เครื่องดื่มและขนม")
        self.assertEqual(res1.amount, Decimal("50.00"))

        res2 = parser.parse_message("ค่าน้ำชา 35", require_prefix=False)
        self.assertIsInstance(res2, parser.ParsedTransaction)
        assert isinstance(res2, parser.ParsedTransaction)
        self.assertEqual(res2.category, "เครื่องดื่มและขนม")
        self.assertEqual(res2.amount, Decimal("35.00"))

        res3 = parser.parse_message("เงินเดือน 45000", require_prefix=False)
        self.assertIsInstance(res3, parser.ParsedTransaction)
        assert isinstance(res3, parser.ParsedTransaction)
        self.assertEqual(res3.tx_type, "income")

        # Pure numbers / dates / plain greetings must still be ignored in 1-on-1 chat
        for ignored in ["สวัสดี", "0812345678", "2026-12-30", "500"]:
            with self.subTest(ignored=ignored):
                self.assertIsNone(parser.parse_message(ignored, require_prefix=False))

    def test_group_chat_ignores_unprefixed(self) -> None:
        for text in ["ค่าขนม 50", "วันนี้กินก๋วยเตี๋ยว 60 บาท", "เงินเดือนออกแล้ว 45000", "#เที่ยวทะเล"]:
            with self.subTest(text=text):
                self.assertIsNone(parser.parse_message(text, require_prefix=True))

    def test_commands_with_and_without_prefix(self) -> None:
        self.assertEqual(parser.parse_message("#สรุป", require_prefix=True).command, "summary_month")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("สรุปวันนี้", require_prefix=False).command, "summary_today")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("ลบล่าสุด", require_prefix=False).command, "undo")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("เปิดกราฟ", require_prefix=False).command, "web")  # type: ignore[union-attr]
        self.assertEqual(parser.parse_message("/help", require_prefix=True).command, "help")  # type: ignore[union-attr]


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

    def test_personal_and_group_isolation(self) -> None:
        secret = "test_line_secret_123"
        os.environ["LINE_CHANNEL_SECRET"] = secret

        body_dict = {
            "events": [
                # 1-on-1 chat WITHOUT prefix -> recorded under U_ALICE
                {
                    "type": "message",
                    "replyToken": "dummy1",
                    "source": {"type": "user", "userId": "U_ALICE"},
                    "message": {"type": "text", "text": "ค่าขนม 50"},
                },
                # Group chat WITHOUT prefix -> ignored
                {
                    "type": "message",
                    "replyToken": "dummy2",
                    "source": {"type": "group", "groupId": "G_FAM", "userId": "U_BOB"},
                    "message": {"type": "text", "text": "ค่าขนม 99"},
                },
                # Group chat WITH prefix by U_BOB -> recorded under U_BOB (separate from U_ALICE!)
                {
                    "type": "message",
                    "replyToken": "dummy3",
                    "source": {"type": "group", "groupId": "G_FAM", "userId": "U_BOB"},
                    "message": {"type": "text", "text": "#ค่าน้ำชา 35"},
                },
            ]
        }
        raw_body = json.dumps(body_dict, ensure_ascii=False)
        sig = base64.b64encode(
            hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).digest()
        ).decode("utf-8")

        bad_resp = webhook_handler.lambda_handler(
            {"headers": {"x-line-signature": "wrong"}, "body": raw_body}, None
        )
        self.assertEqual(bad_resp["statusCode"], 401)

        ok_resp = webhook_handler.lambda_handler(
            {"headers": {"x-line-signature": sig}, "body": raw_body}, None
        )
        self.assertEqual(ok_resp["statusCode"], 200)

        month = db.now_bangkok().strftime("%Y-%m")
        alice_items = self.repo.list_by_prefix("U_ALICE", month)
        bob_items = self.repo.list_by_prefix("U_BOB", month)

        self.assertEqual(len(alice_items), 1)
        self.assertEqual(alice_items[0]["description"], "ค่าขนม")
        self.assertEqual(alice_items[0]["amount"], 50.0)

        self.assertEqual(len(bob_items), 1)
        self.assertEqual(bob_items[0]["description"], "ค่าน้ำชา")
        self.assertEqual(bob_items[0]["amount"], 35.0)

        # Ledger registry returns both users
        ledgers_resp = api_handler.lambda_handler(
            {"requestContext": {"http": {"method": "GET", "path": "/api/ledgers"}}},
            None,
        )
        self.assertEqual(ledgers_resp["statusCode"], 200)
        ledger_ids = {l["ledger_id"] for l in json.loads(ledgers_resp["body"])["ledgers"]}
        self.assertEqual(ledger_ids, {"U_ALICE", "U_BOB"})

    def test_quick_reply_buttons(self) -> None:
        items = line_client.build_quick_reply_items(
            is_group=False,
            dashboard_url="https://expense.nuengkrub.com/?ledger=U_ALICE",
        )
        labels = [i["action"]["label"] for i in items]
        self.assertIn("สรุปวันนี้", labels)
        self.assertIn("เปิดตาราง/กราฟ", labels)
        uri_item = next(i for i in items if i["action"]["type"] == "uri")
        self.assertIn("ledger=U_ALICE", uri_item["action"]["uri"])

    def test_api_crud_summary_export_and_pin(self) -> None:
        # Add via prefix-free LINE syntax from web
        r1 = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "POST", "path": "/api/transactions"}},
                "body": json.dumps({"ledger": "U_NUENG", "message": "เงินเดือน 50000"}),
            },
            None,
        )
        self.assertEqual(r1["statusCode"], 201)

        month = db.now_bangkok().strftime("%Y-%m")
        r2 = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "POST", "path": "/api/transactions"}},
                "body": json.dumps(
                    {
                        "ledger": "U_NUENG",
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

        s_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/summary"}},
                "queryStringParameters": {"ledger": "U_NUENG", "month": month},
            },
            None,
        )
        self.assertEqual(s_resp["statusCode"], 200)
        summary = json.loads(s_resp["body"])
        self.assertEqual(summary["total_income"], 50000.0)
        self.assertEqual(summary["total_expense"], 50.0)

        csv_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/export"}},
                "queryStringParameters": {"ledger": "U_NUENG", "month": month},
            },
            None,
        )
        self.assertEqual(csv_resp["statusCode"], 200)
        self.assertTrue(csv_resp["body"].startswith("\ufeffวันที่,"))
        self.assertIn("ค่าทางด่วน", csv_resp["body"])

        os.environ["DASHBOARD_PIN"] = "2569"
        unauth = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/transactions"}},
                "queryStringParameters": {"ledger": "U_NUENG", "month": month},
            },
            None,
        )
        self.assertEqual(unauth["statusCode"], 401)

        del_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "DELETE", "path": "/api/transactions"}},
                "headers": {"X-Api-Key": "2569"},
                "queryStringParameters": {"ledger": "U_NUENG", "sk": created_sk},
            },
            None,
        )
        self.assertEqual(del_resp["statusCode"], 200)


class _FakeSsmClient:
    def __init__(self, params: dict[str, str]) -> None:
        self.params = params
        self.calls = 0

    def get_parameters_by_path(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls += 1
        prefix = kwargs["Path"].rstrip("/")
        return {
            "Parameters": [
                {"Name": f"{prefix}/{k}", "Value": v} for k, v in self.params.items()
            ]
        }


class TestSsmConfig(unittest.TestCase):
    def setUp(self) -> None:
        import config  # noqa: PLC0415

        self.config = config
        self.config.set_ssm_client(None)
        for key in (
            "SSM_PARAM_PREFIX",
            "LINE_CHANNEL_SECRET",
            "LINE_CHANNEL_ACCESS_TOKEN",
            "DASHBOARD_PIN",
            "DASHBOARD_URL",
        ):
            os.environ.pop(key, None)

    def tearDown(self) -> None:
        self.config.set_ssm_client(None)
        for key in (
            "SSM_PARAM_PREFIX",
            "LINE_CHANNEL_SECRET",
            "LINE_CHANNEL_ACCESS_TOKEN",
            "DASHBOARD_PIN",
            "DASHBOARD_URL",
        ):
            os.environ.pop(key, None)

    def test_ssm_loads_and_caches_with_env_override(self) -> None:
        fake = _FakeSsmClient(
            {
                "LINE_CHANNEL_SECRET": "ssm_secret",
                "LINE_CHANNEL_ACCESS_TOKEN": "ssm_token",
                "DASHBOARD_PIN": "9999",
                "DASHBOARD_URL": "https://d1s3nqtkdxc26n.cloudfront.net",
            }
        )
        self.config.set_ssm_client(fake)
        os.environ["SSM_PARAM_PREFIX"] = "/line-expense-tracker"

        self.assertEqual(self.config.get_setting("LINE_CHANNEL_SECRET"), "ssm_secret")
        self.assertEqual(self.config.get_setting("DASHBOARD_PIN"), "9999")
        self.assertEqual(
            self.config.get_setting("DASHBOARD_URL"),
            "https://d1s3nqtkdxc26n.cloudfront.net",
        )
        # Cached after first get_parameters_by_path call
        self.assertEqual(fake.calls, 1)

        # Explicit env var overrides SSM
        os.environ["DASHBOARD_PIN"] = "2569"
        self.assertEqual(self.config.get_setting("DASHBOARD_PIN"), "2569")


if __name__ == "__main__":
    unittest.main()
