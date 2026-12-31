"""Local development server (Python stdlib + SQLite) to test both API and Dashboard.

Run:
    python3 backend/src/local_server.py
"""

from __future__ import annotations

import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

sys.path.insert(0, str(SRC_DIR))

os.environ.setdefault("USE_SQLITE", "1")
os.environ.setdefault("SQLITE_DB_PATH", str(PROJECT_ROOT / "local_expenses.db"))
os.environ.setdefault("DASHBOARD_URL", "http://localhost:8080")

from api_handler import lambda_handler as api_lambda  # noqa: E402
from db import SQLiteRepository, get_repository, now_bangkok  # noqa: E402
from webhook_handler import lambda_handler as webhook_lambda  # noqa: E402

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def seed_sample_data_if_empty(repo: SQLiteRepository) -> None:
    month = now_bangkok().strftime("%Y-%m")
    if repo.list_by_prefix("default", month):
        return

    samples = [
        ("income", "เงินเดือนและรายได้", "เงินเดือน", 48000, "#เงินเดือน 48000", f"{month}-01T09:00:00+07:00"),
        ("income", "เงินออมและเงินฝาก", "เงินฝาก", 5000, "#เงินฝาก 5000", f"{month}-02T10:15:00+07:00"),
        ("expense", "อาหาร", "ข้าวเช้า", 55, "#ข้าวเช้า 55", f"{month}-02T07:45:00+07:00"),
        ("expense", "เครื่องดื่มและขนม", "ค่ากาแฟ", 75, "#ค่ากาแฟ 75", f"{month}-02T08:30:00+07:00"),
        ("expense", "เดินทาง", "ค่าทางด่วน", 50, "#ค่าทางด่วน 50", f"{month}-02T09:05:00+07:00"),
        ("expense", "อาหาร", "ค่าเตี๋ยว", 65, "#ค่าเตี๋ยว 65", f"{month}-03T12:15:00+07:00"),
        ("expense", "เครื่องดื่มและขนม", "ค่าเค็ก", 135, "#ค่าเค็ก 135", f"{month}-04T15:20:00+07:00"),
        ("expense", "ครอบครัว", "ให้เงินลูก", 300, "#ให้เงินลูก 300", f"{month}-05T07:10:00+07:00"),
        ("expense", "เดินทาง", "ค่าจอดรถ", 40, "#ค่าจอดรถ 40", f"{month}-06T18:30:00+07:00"),
        ("expense", "อาหาร", "ข้าวเที่ยง", 85, "#ข้าวเที่ยง 85", f"{month}-08T12:30:00+07:00"),
        ("expense", "เครื่องดื่มและขนม", "ค่าขนม", 60, "#ค่าขนม 60", f"{month}-10T16:00:00+07:00"),
        ("income", "เงินออมและเงินฝาก", "เงินเก็บ", 3500, "#เงินเก็บ 3500", f"{month}-15T11:00:00+07:00"),
        ("expense", "บิลและที่อยู่อาศัย", "ค่าไฟ", 1850, "#ค่าไฟ 1850", f"{month}-18T14:00:00+07:00"),
        ("expense", "อาหาร", "ก๋วยเตี๋ยว", 70, "#ก๋วยเตี๋ยว 70", f"{month}-22T12:10:00+07:00"),
        ("expense", "ครอบครัว", "ให้เงินลูก", 500, "#ให้เงินลูก 500", f"{month}-25T07:30:00+07:00"),
    ]
    for tx_type, cat, desc, amt, raw, ts in samples:
        repo.add_transaction(
            ledger_id="default",
            tx_type=tx_type,
            category=cat,
            description=desc,
            amount=amt,
            raw_text=raw,
            source="line",
            created_at=ts,
        )


class LocalDevHandler(BaseHTTPRequestHandler):
    def _build_lambda_event(self, method: str) -> dict:
        parsed = urlparse(self.path)
        query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8") if length > 0 else ""
        return {
            "requestContext": {"http": {"method": method, "path": parsed.path}},
            "rawPath": parsed.path,
            "queryStringParameters": query,
            "headers": dict(self.headers.items()),
            "body": body,
            "isBase64Encoded": False,
        }

    def _send_lambda_response(self, resp: dict) -> None:
        self.send_response(resp.get("statusCode", 200))
        for k, v in (resp.get("headers") or {}).items():
            self.send_header(k, v)
        self.end_headers()
        body = resp.get("body") or ""
        if body:
            self.wfile.write(body.encode("utf-8"))

    def _handle_request(self, method: str) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            resp = api_lambda(self._build_lambda_event(method), None)
            self._send_lambda_response(resp)
            return
        if parsed.path == "/webhook" and method == "POST":
            resp = webhook_lambda(self._build_lambda_event(method), None)
            self._send_lambda_response(resp)
            return

        # Serve static frontend files
        rel = parsed.path.lstrip("/") or "index.html"
        target = (FRONTEND_DIR / rel).resolve()
        if not str(target).startswith(str(FRONTEND_DIR.resolve())) or not target.is_file():
            target = FRONTEND_DIR / "index.html"
        content = target.read_bytes()
        mime = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        self._handle_request("GET")

    def do_POST(self) -> None:
        self._handle_request("POST")

    def do_PUT(self) -> None:
        self._handle_request("PUT")

    def do_DELETE(self) -> None:
        self._handle_request("DELETE")

    def do_OPTIONS(self) -> None:
        self._handle_request("OPTIONS")


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    repo = get_repository()
    if isinstance(repo, SQLiteRepository):
        seed_sample_data_if_empty(repo)
    server = ThreadingHTTPServer(("127.0.0.1", port), LocalDevHandler)
    print(f"LINE Expense Tracker local server running on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
