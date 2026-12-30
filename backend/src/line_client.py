"""Lightweight LINE Messaging API helper using Python standard library.

Avoids heavy third-party dependencies so AWS Lambda cold starts stay fast.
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


def reply_text(reply_token: str, text: str, channel_access_token: str) -> dict[str, Any]:
    """Send a text reply via LINE Messaging API Reply endpoint."""
    if not reply_token or not channel_access_token:
        return {"skipped": True}

    payload = json.dumps(
        {
            "replyToken": reply_token,
            "messages": [{"type": "text", "text": text[:4900]}],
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
