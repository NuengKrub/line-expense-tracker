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
import scheduler_handler  # noqa: E402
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

        # Multi-user listing endpoint is disabled for privacy (403)
        ledgers_resp = api_handler.lambda_handler(
            {"requestContext": {"http": {"method": "GET", "path": "/api/ledgers"}}},
            None,
        )
        self.assertEqual(ledgers_resp["statusCode"], 403)

        # Unsigned request is blocked (403)
        unsigned_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/transactions"}},
                "queryStringParameters": {"ledger": "U_ALICE", "month": month},
            },
            None,
        )
        self.assertEqual(unsigned_resp["statusCode"], 403)

        # Alice's signed token can read ONLY Alice's data, NEVER Bob's
        import config  # noqa: PLC0415

        alice_sig = config.sign_ledger("U_ALICE")
        alice_me = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/me"}},
                "headers": {"X-Ledger-Id": "U_ALICE", "X-Ledger-Sig": alice_sig},
            },
            None,
        )
        self.assertEqual(alice_me["statusCode"], 200)
        self.assertEqual(json.loads(alice_me["body"])["ledger_id"], "U_ALICE")

        cross_user_attempt = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/transactions"}},
                "headers": {"X-Ledger-Id": "U_BOB", "X-Ledger-Sig": alice_sig},
                "queryStringParameters": {"month": month},
            },
            None,
        )
        self.assertEqual(cross_user_attempt["statusCode"], 403)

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


class TestSlipAndBankBreakdown(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = db.SQLiteRepository(":memory:")
        db.set_repository(self.repo)
        os.environ["DASHBOARD_URL"] = "https://expense.nuengkrub.com"
        os.environ.pop("DASHBOARD_PIN", None)

    def tearDown(self) -> None:
        db.set_repository(None)

    def test_text_parser_bank_tags_and_command(self) -> None:
        r1 = parser.parse_message("ค่ากาแฟ 75 kbank", require_prefix=False)
        self.assertIsInstance(r1, parser.ParsedTransaction)
        assert isinstance(r1, parser.ParsedTransaction)
        self.assertEqual(r1.description, "ค่ากาแฟ")
        self.assertEqual(r1.amount, Decimal("75.00"))
        self.assertEqual(r1.bank, "กสิกรไทย (KBANK)")

        r2 = parser.parse_message("#ค่าทางด่วน 50 scb", require_prefix=True)
        self.assertIsInstance(r2, parser.ParsedTransaction)
        assert isinstance(r2, parser.ParsedTransaction)
        self.assertEqual(r2.bank, "ไทยพาณิชย์ (SCB)")

        cmd = parser.parse_message("สรุปธนาคาร", require_prefix=False)
        self.assertIsInstance(cmd, parser.ParsedCommand)
        assert isinstance(cmd, parser.ParsedCommand)
        self.assertEqual(cmd.command, "summary_banks")

    def test_slip_reader_be_year_and_dedup_and_bank_summary(self) -> None:
        import slip_reader  # noqa: PLC0415

        # Non-slip image rejected
        not_slip = slip_reader.parse_slip_payload({"is_slip": False})
        self.assertFalse(not_slip.is_slip)

        # Thai slip with Buddhist Era year 2569 -> converted to 2026
        slip1 = slip_reader.parse_slip_payload(
            {
                "is_slip": True,
                "type": "expense",
                "bank": "K PLUS",
                "amount": 185.5,
                "recipient": "ร้านกาแฟอเมซอน",
                "memo": "กาแฟเช้า",
                "tx_date": "2569-12-30",
                "tx_time": "08:45",
                "ref_id": "0143651234567890",
                "category": "เครื่องดื่มและขนม",
            }
        )
        self.assertTrue(slip1.is_slip)
        self.assertEqual(slip1.bank, "กสิกรไทย (KBANK)")
        self.assertEqual(slip1.tx_datetime, "2026-12-30T08:45:00+07:00")
        self.assertEqual(slip1.category, "เครื่องดื่มและขนม")

        # First save succeeds
        o1 = webhook_handler.process_slip_result(
            slip=slip1, ledger_id="U_NUENG", user_id="U_NUENG", user_name="NuEngKruB"
        )
        self.assertEqual(o1["action"], "recorded_slip")
        self.assertIn("กสิกรไทย (KBANK)", o1["reply"])

        # Sending the exact same slip again is blocked by Ref ID duplicate check!
        o_dup = webhook_handler.process_slip_result(
            slip=slip1, ledger_id="U_NUENG", user_id="U_NUENG", user_name="NuEngKruB"
        )
        self.assertEqual(o_dup["action"], "duplicate_slip")
        self.assertIn("บันทึกไปแล้ว", o_dup["reply"])

        # Add a second slip from SCB
        slip2 = slip_reader.parse_slip_payload(
            {
                "is_slip": True,
                "type": "expense",
                "bank": "SCB",
                "amount": 320,
                "recipient": "ปตท. พระราม 9",
                "memo": "เติมน้ำมัน",
                "tx_date": "2026-12-30",
                "tx_time": "17:10",
                "ref_id": "20261230SCB999",
                "category": "เดินทาง",
            }
        )
        o2 = webhook_handler.process_slip_result(
            slip=slip2, ledger_id="U_NUENG", user_id="U_NUENG", user_name="NuEngKruB"
        )
        self.assertEqual(o2["action"], "recorded_slip")

        # Check summary_banks command and /api/summary expense_by_bank
        bank_cmd = webhook_handler.process_text_message(
            text="สรุปธนาคาร 2026-12", ledger_id="U_NUENG", require_prefix=False
        )
        self.assertIn("ไทยพาณิชย์ (SCB)", bank_cmd["reply"])
        self.assertIn("กสิกรไทย (KBANK)", bank_cmd["reply"])

        summary_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/summary"}},
                "queryStringParameters": {"ledger": "U_NUENG", "month": "2026-12"},
            },
            None,
        )
        summary = json.loads(summary_resp["body"])
        by_bank = {b["bank"]: b["total"] for b in summary["expense_by_bank"]}
        self.assertEqual(by_bank["ไทยพาณิชย์ (SCB)"], 320.0)
        self.assertEqual(by_bank["กสิกรไทย (KBANK)"], 185.5)

        # Undo deletes latest slip AND frees its Ref ID so it can be re-sent if needed
        webhook_handler.process_text_message(
            text="ลบล่าสุด", ledger_id="U_NUENG", require_prefix=False
        )
        self.assertIsNone(self.repo.find_by_ref_id("U_NUENG", "20261230SCB999"))


class TestNewFeaturesPack(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = db.SQLiteRepository(":memory:")
        db.set_repository(self.repo)
        os.environ["DASHBOARD_URL"] = "https://expense.nuengkrub.com"
        os.environ.pop("DASHBOARD_PIN", None)
        os.environ.pop("LINE_CHANNEL_SECRET", None)

    def tearDown(self) -> None:
        db.set_repository(None)

    def test_edit_transaction_and_date_move(self) -> None:
        add_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "POST", "path": "/api/transactions"}},
                "body": json.dumps(
                    {
                        "ledger": "U_EDIT",
                        "type": "expense",
                        "description": "ค่าซักผ้า",
                        "category": "รายจ่ายทั่วไป",
                        "bank": "",
                        "amount": 160,
                        "tx_date": "2026-12-10",
                    }
                ),
            },
            None,
        )
        self.assertEqual(add_resp["statusCode"], 201)
        old_sk = json.loads(add_resp["body"])["transaction"]["sk"]

        edit_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "PUT", "path": "/api/transactions"}},
                "body": json.dumps(
                    {
                        "ledger": "U_EDIT",
                        "sk": old_sk,
                        "type": "expense",
                        "description": "ค่าซักอบรีด",
                        "category": "ของใช้ในบ้าน",
                        "bank": "ทีทีบี (ttb)",
                        "amount": 180,
                        "tx_date": "2026-11-28",
                    }
                ),
            },
            None,
        )
        self.assertEqual(edit_resp["statusCode"], 200)
        updated = json.loads(edit_resp["body"])["transaction"]
        self.assertEqual(updated["amount"], 180.0)
        self.assertEqual(updated["category"], "ของใช้ในบ้าน")
        self.assertEqual(updated["bank"], "ทีทีบี (ttb)")
        self.assertEqual(updated["month"], "2026-11")

        # Old month is now empty, new month contains updated item
        self.assertEqual(len(self.repo.list_by_prefix("U_EDIT", "2026-12")), 0)
        self.assertEqual(len(self.repo.list_by_prefix("U_EDIT", "2026-11")), 1)

    def test_custom_rules_multiline_and_budget_alerts_and_emojis(self) -> None:
        # Save custom category, keyword rule ("ซักผ้า" -> "ของใช้ในบ้าน"), and tight budgets
        put_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "PUT", "path": "/api/settings"}},
                "headers": {"X-Ledger-Id": "U_PACK"},
                "body": json.dumps(
                    {
                        "budgets": {
                            "monthly_total": 1000,
                            "categories": {"ของใช้ในบ้าน": 200, "เครื่องดื่มและขนม": 100},
                        },
                        "custom_categories": [{"name": "ของใช้ในบ้าน", "type": "expense"}],
                        "custom_rules": [
                            {"keyword": "ซักผ้า", "category": "ของใช้ในบ้าน", "type": "expense"}
                        ],
                    }
                ),
            },
            None,
        )
        self.assertEqual(put_resp["statusCode"], 200)

        # Multi-line message triggers custom rule + bank tags + category budget alert + emojis!
        multi = webhook_handler.process_text_message(
            text="ค่าซักผ้า 160\nกาแฟ 120 kbank\nค่าทางด่วน 50 scb",
            ledger_id="U_PACK",
            user_name="NuEngKruB",
            require_prefix=False,
        )
        self.assertEqual(multi["action"], "recorded")
        self.assertEqual(multi["count"], 3)
        self.assertIn("บันทึกครบ 3 รายการแล้ว", multi["reply"])
        # Custom rule applied to ค่าซักผ้า -> ของใช้ในบ้าน (160/200 = 80% warning!)
        self.assertIn("ของใช้ในบ้าน", multi["reply"])
        self.assertIn("⚠️", multi["reply"])
        # กาแฟ 120 exceeds 100 budget -> 🚨 exceeded alert!
        self.assertIn("🚨", multi["reply"])

        month = db.now_bangkok().strftime("%Y-%m")
        s_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/summary"}},
                "headers": {"X-Ledger-Id": "U_PACK"},
                "queryStringParameters": {"month": month},
            },
            None,
        )
        summary = json.loads(s_resp["body"])
        self.assertEqual(summary["budget_status"]["overall"]["limit"], 1000.0)
        cat_status = {c["category"]: c["status"] for c in summary["budget_status"]["categories"]}
        self.assertEqual(cat_status["ของใช้ในบ้าน"], "warning")
        self.assertEqual(cat_status["เครื่องดื่มและขนม"], "exceeded")

    def test_yearly_summary_api_csv_and_line_command(self) -> None:
        self.repo.add_transaction(
            ledger_id="U_YEAR",
            tx_type="income",
            category="เงินเดือนและรายได้",
            description="เงินเดือน",
            amount=45000,
            created_at="2026-01-25T09:00:00+07:00",
        )
        self.repo.add_transaction(
            ledger_id="U_YEAR",
            tx_type="expense",
            category="อาหาร",
            bank="กสิกรไทย (KBANK)",
            description="ค่าเตี๋ยว",
            amount=1500,
            created_at="2026-06-12T12:00:00+07:00",
        )
        self.repo.add_transaction(
            ledger_id="U_YEAR",
            tx_type="expense",
            category="เดินทาง",
            bank="ไทยพาณิชย์ (SCB)",
            description="ค่าทางด่วน",
            amount=500,
            created_at="2026-12-30T10:00:00+07:00",
        )

        yr_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/yearly"}},
                "headers": {"X-Ledger-Id": "U_YEAR"},
                "queryStringParameters": {"year": "2026"},
            },
            None,
        )
        self.assertEqual(yr_resp["statusCode"], 200)
        yr_data = json.loads(yr_resp["body"])
        self.assertEqual(yr_data["total_income"], 45000.0)
        self.assertEqual(yr_data["total_expense"], 2000.0)
        self.assertEqual(len(yr_data["months"]), 12)

        # Full-year CSV export
        csv_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/export"}},
                "headers": {"X-Ledger-Id": "U_YEAR"},
                "queryStringParameters": {"year": "2026"},
            },
            None,
        )
        self.assertEqual(csv_resp["statusCode"], 200)
        self.assertIn("expenses-year-2026.csv", csv_resp["headers"]["Content-Disposition"])
        self.assertIn("ค่าเตี๋ยว", csv_resp["body"])
        self.assertIn("ค่าทางด่วน", csv_resp["body"])

        # LINE yearly command with Buddhist year 2569 -> 2026
        line_yr = webhook_handler.process_text_message(
            text="สรุปปี 2569", ledger_id="U_YEAR", require_prefix=False
        )
        self.assertIn("สรุปยอดทั้งปี 2569", line_yr["reply"])
        self.assertIn("45,000", line_yr["reply"])

    def test_daily_details_api_csv_and_line_commands(self) -> None:
        self.repo.add_transaction(
            ledger_id="U_DAY",
            tx_type="income",
            category="เงินเดือนและรายได้",
            description="เงินเดือน",
            amount=30000,
            created_at="2026-12-30T08:30:00+07:00",
        )
        self.repo.add_transaction(
            ledger_id="U_DAY",
            tx_type="expense",
            category="เครื่องดื่มและขนม",
            bank="กสิกรไทย (KBANK)",
            description="กาแฟ",
            amount=75,
            created_at="2026-12-30T09:15:00+07:00",
        )
        self.repo.add_transaction(
            ledger_id="U_DAY",
            tx_type="expense",
            category="อาหาร",
            bank="ไทยพาณิชย์ (SCB)",
            description="ค่าเตี๋ยว",
            amount=60,
            created_at="2026-12-30T12:20:00+07:00",
        )
        # Another day should NOT appear in 2026-12-30 daily query
        self.repo.add_transaction(
            ledger_id="U_DAY",
            tx_type="expense",
            category="เดินทาง",
            description="ค่าทางด่วน",
            amount=50,
            created_at="2026-12-29T18:00:00+07:00",
        )

        # GET /api/daily with Buddhist year 2569-12-30 -> 2026-12-30
        d_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/daily"}},
                "headers": {"X-Ledger-Id": "U_DAY"},
                "queryStringParameters": {"date": "2569-12-30"},
            },
            None,
        )
        self.assertEqual(d_resp["statusCode"], 200)
        d_data = json.loads(d_resp["body"])
        self.assertEqual(d_data["date"], "2026-12-30")
        self.assertEqual(d_data["total_income"], 30000.0)
        self.assertEqual(d_data["total_expense"], 135.0)
        self.assertEqual(d_data["net_balance"], 29865.0)
        self.assertEqual(d_data["tx_count"], 3)
        self.assertEqual(len(d_data["items"]), 3)
        banks = {b["bank"]: b["total"] for b in d_data["expense_by_bank"]}
        self.assertEqual(banks["กสิกรไทย (KBANK)"], 75.0)
        self.assertEqual(banks["ไทยพาณิชย์ (SCB)"], 60.0)

        # Single-day CSV export
        csv_resp = api_handler.lambda_handler(
            {
                "requestContext": {"http": {"method": "GET", "path": "/api/export"}},
                "headers": {"X-Ledger-Id": "U_DAY"},
                "queryStringParameters": {"date": "2026-12-30"},
            },
            None,
        )
        self.assertEqual(csv_resp["statusCode"], 200)
        self.assertIn("expenses-day-2026-12-30.csv", csv_resp["headers"]["Content-Disposition"])
        self.assertIn("กาแฟ", csv_resp["body"])
        self.assertIn("ค่าเตี๋ยว", csv_resp["body"])
        self.assertNotIn("ค่าทางด่วน", csv_resp["body"])

        # LINE command: รายวัน 2026-12-30 (and Buddhist year)
        line_day = webhook_handler.process_text_message(
            text="รายวัน 2569-12-30", ledger_id="U_DAY", require_prefix=False
        )
        self.assertEqual(line_day["command"], "summary_day")
        self.assertIn("09:15", line_day["reply"])
        self.assertIn("กาแฟ", line_day["reply"])
        self.assertIn("ค่าเตี๋ยว", line_day["reply"])
        self.assertIn("กสิกรไทย (KBANK)", line_day["reply"])
        self.assertIn("135", line_day["reply"])

        # LINE command: สรุปวันนี้ (when recording today)
        webhook_handler.process_text_message(
            text="ค่าขนม 45 kbank", ledger_id="U_DAY", require_prefix=False
        )
        line_today = webhook_handler.process_text_message(
            text="สรุปวันนี้", ledger_id="U_DAY", require_prefix=False
        )
        self.assertEqual(line_today["command"], "summary_today")
        self.assertIn("ค่าขนม", line_today["reply"])
        self.assertIn("45", line_today["reply"])

        # LINE command: รายวัน เมื่อวาน
        line_yest = webhook_handler.process_text_message(
            text="รายวัน เมื่อวาน", ledger_id="U_DAY", require_prefix=False
        )
        self.assertEqual(line_yest["command"], "summary_day")
        self.assertIn("รายละเอียดประจำวัน", line_yest["reply"])

    def test_scheduled_summaries_and_notification_toggles(self) -> None:
        uid1 = "U11111111111111111111"
        uid2 = "U22222222222222222222"

        # Add transactions for uid1 on 2026-12-31 and a non-LINE local ledger ("default")
        self.repo.add_transaction(
            ledger_id=uid1,
            tx_type="income",
            category="เงินเดือนและรายได้",
            description="เงินเดือน",
            amount=40000,
            user_name="NuEngKruB",
            created_at="2026-12-31T08:00:00+07:00",
        )
        self.repo.add_transaction(
            ledger_id=uid1,
            tx_type="expense",
            category="เครื่องดื่มและขนม",
            bank="กสิกรไทย (KBANK)",
            description="กาแฟ",
            amount=85,
            user_name="NuEngKruB",
            created_at="2026-12-31T10:30:00+07:00",
        )
        self.repo.add_transaction(
            ledger_id="default",
            tx_type="expense",
            category="อาหาร",
            description="ค่าข้าว",
            amount=60,
            created_at="2026-12-31T12:00:00+07:00",
        )
        # uid2 has a transaction but disables daily push via LINE command
        self.repo.add_transaction(
            ledger_id=uid2,
            tx_type="expense",
            category="อาหาร",
            description="ก๋วยเตี๋ยว",
            amount=55,
            user_name="UserTwo",
            created_at="2026-12-31T12:15:00+07:00",
        )

        off_res = webhook_handler.process_text_message(
            text="แจ้งเตือน รายวัน ปิด", ledger_id=uid2, require_prefix=False
        )
        self.assertEqual(off_res["command"], "notifications")
        self.assertFalse(off_res["notifications"]["daily_summary"])
        self.assertTrue(off_res["notifications"]["monthly_summary"])

        # Dry-run daily scheduled summary for 2026-12-31
        daily_res = scheduler_handler.lambda_handler(
            {"mode": "daily", "date": "2026-12-31", "dry_run": True}, None
        )
        self.assertEqual(daily_res["pushed_count"], 1)
        self.assertEqual(daily_res["pushed"][0]["ledger_id"], uid1)
        self.assertIn("กาแฟ", daily_res["pushed"][0]["preview"])
        self.assertIn("view=daily&date=2026-12-31", daily_res["pushed"][0]["preview"])
        skip_reasons = {s["ledger_id"]: s["reason"] for s in daily_res["skipped"]}
        self.assertEqual(skip_reasons["default"], "non_line_ledger")
        self.assertEqual(skip_reasons[uid2], "daily_disabled")

        # Dry-run monthly scheduled summary for 2026-12 (both uid1 and uid2 have monthly enabled)
        monthly_res = scheduler_handler.lambda_handler(
            {"mode": "monthly", "month": "2026-12", "dry_run": True}, None
        )
        self.assertEqual(monthly_res["pushed_count"], 2)
        previews = {p["ledger_id"]: p["preview"] for p in monthly_res["pushed"]}
        self.assertIn("ธันวาคม 2569", previews[uid1])
        self.assertIn("กสิกรไทย (KBANK)", previews[uid1])

        # Re-enable all via LINE command and verify persistence
        on_res = webhook_handler.process_text_message(
            text="แจ้งเตือน เปิด", ledger_id=uid2, require_prefix=False
        )
        self.assertTrue(on_res["notifications"]["daily_summary"])
        self.assertTrue(on_res["notifications"]["monthly_summary"])


if __name__ == "__main__":
    unittest.main()
