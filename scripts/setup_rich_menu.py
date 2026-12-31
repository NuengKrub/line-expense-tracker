#!/usr/bin/env python3
"""Create, upload, and activate the default 6-button LINE Rich Menu for N-save.

Usage:
  python3 scripts/setup_rich_menu.py [stack-name] [region] [--force]

Reads LINE_CHANNEL_ACCESS_TOKEN from environment or AWS SSM Parameter Store
(/<stack-name>/LINE_CHANNEL_ACCESS_TOKEN). Idempotent by default unless --force.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

LINE_API = "https://api.line.me/v2/bot"
LINE_DATA_API = "https://api-data.line.me/v2/bot"
MENU_NAME = "N-save Expense Menu v1"
CHAT_BAR_TEXT = "เมนู N-save"

RICH_MENU_DEFINITION: dict[str, Any] = {
    "size": {"width": 2500, "height": 843},
    "selected": True,
    "name": MENU_NAME,
    "chatBarText": CHAT_BAR_TEXT,
    "areas": [
        # Row 1
        {
            "bounds": {"x": 0, "y": 0, "width": 833, "height": 421},
            "action": {"type": "message", "label": "รายวัน", "text": "สรุปวันนี้"},
        },
        {
            "bounds": {"x": 833, "y": 0, "width": 834, "height": 421},
            "action": {"type": "message", "label": "สรุปเดือนนี้", "text": "สรุป"},
        },
        {
            "bounds": {"x": 1667, "y": 0, "width": 833, "height": 421},
            "action": {"type": "message", "label": "เปิดกราฟ", "text": "เปิดกราฟ"},
        },
        # Row 2
        {
            "bounds": {"x": 0, "y": 421, "width": 833, "height": 422},
            "action": {"type": "message", "label": "สรุปธนาคาร", "text": "สรุปธนาคาร"},
        },
        {
            "bounds": {"x": 833, "y": 421, "width": 834, "height": 422},
            "action": {"type": "message", "label": "สรุปทั้งปี", "text": "สรุปปี"},
        },
        {
            "bounds": {"x": 1667, "y": 421, "width": 833, "height": 422},
            "action": {"type": "message", "label": "ลบล่าสุด", "text": "ลบล่าสุด"},
        },
    ],
}


def _get_token(stack_name: str, region: str) -> str:
    env_tok = (os.environ.get("LINE_CHANNEL_ACCESS_TOKEN") or "").strip()
    if env_tok:
        return env_tok

    param_name = f"/{stack_name}/LINE_CHANNEL_ACCESS_TOKEN"

    # Prefer AWS CLI (always preinstalled in AWS CloudShell even when boto3 is not in python3)
    try:
        out = subprocess.check_output(
            [
                "aws",
                "ssm",
                "get-parameter",
                "--name",
                param_name,
                "--with-decryption",
                "--region",
                region,
                "--query",
                "Parameter.Value",
                "--output",
                "text",
            ],
            stderr=subprocess.PIPE,
            text=True,
        ).strip()
        if out and out != "None":
            return out
    except Exception:
        pass

    # Fallback to boto3 if available
    import boto3  # type: ignore[import-untyped]

    ssm = boto3.client("ssm", region_name=region)
    resp = ssm.get_parameter(Name=param_name, WithDecryption=True)
    return str(resp["Parameter"]["Value"]).strip()


def _line_request(
    url: str,
    token: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    content_type: str = "application/json; charset=utf-8",
) -> tuple[int, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if body:
        headers["Content-Type"] = content_type
    elif body is not None:
        headers["Content-Length"] = "0"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        return exc.code, err


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv[1:]
    stack_name = args[0] if len(args) >= 1 else "line-expense-tracker"
    region = args[1] if len(args) >= 2 else "ap-south-1"

    repo_root = Path(__file__).resolve().parent.parent
    img_path = repo_root / "assets" / "rich_menu.png"
    if not img_path.exists():
        print(f"ERROR: Rich menu image not found at {img_path}", file=sys.stderr)
        return 1

    token = _get_token(stack_name, region)
    if not token:
        print("ERROR: Missing LINE_CHANNEL_ACCESS_TOKEN", file=sys.stderr)
        return 1

    # Check existing menus & current default
    status, raw_list = _line_request(f"{LINE_API}/richmenu/list", token)
    existing = json.loads(raw_list).get("richmenus", []) if status == 200 else []

    def_status, raw_def = _line_request(f"{LINE_API}/user/all/richmenu", token)
    current_default_id = json.loads(raw_def).get("richMenuId", "") if def_status == 200 else ""

    if not force and current_default_id:
        for m in existing:
            if m.get("richMenuId") == current_default_id and m.get("name") == MENU_NAME:
                print(f"Rich Menu '{MENU_NAME}' is already active ({current_default_id}).")
                return 0

    # 1. Create new rich menu
    c_status, c_raw = _line_request(
        f"{LINE_API}/richmenu",
        token,
        method="POST",
        body=json.dumps(RICH_MENU_DEFINITION, ensure_ascii=False).encode("utf-8"),
    )
    if c_status != 200:
        print(f"ERROR: Failed to create Rich Menu ({c_status}): {c_raw}", file=sys.stderr)
        return 1
    rich_menu_id = json.loads(c_raw)["richMenuId"]
    print(f"Created Rich Menu: {rich_menu_id}")

    # 2. Upload image
    img_bytes = img_path.read_bytes()
    u_status, u_raw = _line_request(
        f"{LINE_DATA_API}/richmenu/{rich_menu_id}/content",
        token,
        method="POST",
        body=img_bytes,
        content_type="image/png",
    )
    if u_status != 200:
        print(f"ERROR: Failed to upload Rich Menu image ({u_status}): {u_raw}", file=sys.stderr)
        return 1
    print(f"Uploaded Rich Menu image ({len(img_bytes) / 1024:.1f} KB)")

    # 3. Set as default for all users
    s_status, s_raw = _line_request(
        f"{LINE_API}/user/all/richmenu/{rich_menu_id}",
        token,
        method="POST",
        body=b"",
    )
    if s_status != 200:
        print(f"ERROR: Failed to set default Rich Menu ({s_status}): {s_raw}", file=sys.stderr)
        return 1
    print(f"Activated default Rich Menu '{MENU_NAME}' ({rich_menu_id})!")

    # 4. Clean up previous N-save menus so the account stays tidy
    for m in existing:
        old_id = m.get("richMenuId", "")
        if old_id and old_id != rich_menu_id and str(m.get("name", "")).startswith("N-save"):
            _line_request(f"{LINE_API}/richmenu/{old_id}", token, method="DELETE")
            print(f"Removed old Rich Menu: {old_id}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
