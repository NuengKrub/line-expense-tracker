"""Lightweight LINE Messaging API helper using Python standard library.

Supports:
  - HMAC-SHA256 webhook signature verification
  - Reply API with optional Quick Reply menu buttons
  - User display name lookup (1-on-1 chat, group chat, or room chat)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import urllib.error
import urllib.request
from typing import Any

LINE_REPLY_ENDPOINT = "https://api.line.me/v2/bot/message/reply"
LINE_API_BASE = "https://api.line.me/v2/bot"


def verify_signature(body: bytes, signature: str, channel_secret: str) -> bool:
    """Verify X-Line-Signature HMAC-SHA256 header."""
    if not signature or not channel_secret:
        return False
    digest = hmac.new(
        channel_secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, signature.strip())


def build_quick_reply_items(
    *,
    is_group: bool = False,
    dashboard_url: str = "",
) -> list[dict[str, Any]]:
    """Build tappable Quick Reply buttons shown at the bottom of the LINE chat."""
    prefix = "#" if is_group else ""
    items: list[dict[str, Any]] = [
        {
            "type": "action",
            "action": {
                "type": "message",
                "label": "สรุปวันนี้",
                "text": f"{prefix}สรุปวันนี้",
            },
        },
        {
            "type": "action",
            "action": {
                "type": "message",
                "label": "สรุปเดือนนี้",
                "text": f"{prefix}สรุป",
            },
        },
    ]

    if dashboard_url and dashboard_url.startswith("https://"):
        items.append(
            {
                "type": "action",
                "action": {
                    "type": "uri",
                    "label": "เปิดตาราง/กราฟ",
                    "uri": dashboard_url,
                },
            }
        )
    else:
        items.append(
            {
                "type": "action",
                "action": {
                    "type": "message",
                    "label": "เปิดกราฟ",
                    "text": f"{prefix}เปิดกราฟ",
                },
            }
        )

    items.extend(
        [
            {
                "type": "action",
                "action": {
                    "type": "message",
                    "label": "ลบล่าสุด",
                    "text": f"{prefix}ลบล่าสุด",
                },
            },
            {
                "type": "action",
                "action": {
                    "type": "message",
                    "label": "วิธีใช้",
                    "text": f"{prefix}วิธีใช้",
                },
            },
        ]
    )
    return items


def reply_text(
    reply_token: str,
    text: str,
    channel_access_token: str,
    *,
    quick_reply_items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send a text reply (with optional Quick Reply buttons) via LINE Reply API."""
    if not reply_token or not channel_access_token:
        return {"skipped": True}

    message_obj: dict[str, Any] = {"type": "text", "text": text[:4900]}
    if quick_reply_items:
        message_obj["quickReply"] = {"items": quick_reply_items[:13]}

    payload = json.dumps(
        {
            "replyToken": reply_token,
            "messages": [message_obj],
        },
        ensure_ascii=False,
    ).encode("utf-8")

    request = urllib.request.Request(
        LINE_REPLY_ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {channel_access_token}",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=8) as resp:
            raw = resp.read().decode("utf-8")
            return {"status": resp.status, "body": raw}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LINE reply failed ({exc.code}): {err_body}") from exc


def get_user_display_name(
    *,
    user_id: str,
    channel_access_token: str,
    group_id: str = "",
    room_id: str = "",
) -> str:
    """Fetch a LINE user's display name for personal, group, or room chats.

    Falls back gracefully to empty string if the user hasn't added the bot as friend
    or if the API call times out.
    """
    if not user_id or not channel_access_token:
        return ""

    if group_id:
        url = f"{LINE_API_BASE}/group/{group_id}/member/{user_id}"
    elif room_id:
        url = f"{LINE_API_BASE}/room/{room_id}/member/{user_id}"
    else:
        url = f"{LINE_API_BASE}/profile/{user_id}"

    request = urllib.request.Request(
        url,
        method="GET",
        headers={"Authorization": f"Bearer {channel_access_token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("displayName") or "").strip()
    except Exception:
        return ""
