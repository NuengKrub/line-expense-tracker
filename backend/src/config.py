"""Runtime configuration loader supporting AWS SSM Parameter Store + env vars.

Lookup priority for each key (e.g. LINE_CHANNEL_SECRET, LINE_CHANNEL_ACCESS_TOKEN,
DASHBOARD_PIN, DASHBOARD_URL):
  1. Non-empty environment variable (useful for local dev, tests, or explicit overrides)
  2. AWS SSM Parameter Store under SSM_PARAM_PREFIX (e.g. /line-expense-tracker/<KEY>)
     cached in memory with a short TTL so secret rotations apply without redeploying
  3. Caller-supplied default value
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 300.0
_ssm_cache: dict[str, str] = {}
_ssm_cache_loaded_at: float = 0.0
_ssm_client_override: Any = None


def clear_cache() -> None:
    """Clear in-memory SSM parameter cache (primarily for tests)."""
    global _ssm_cache, _ssm_cache_loaded_at
    _ssm_cache = {}
    _ssm_cache_loaded_at = 0.0


def set_ssm_client(client: Any) -> None:
    """Inject a mock/custom SSM client for unit testing."""
    global _ssm_client_override
    _ssm_client_override = client
    clear_cache()


def _load_ssm_parameters(prefix: str) -> dict[str, str]:
    global _ssm_cache, _ssm_cache_loaded_at

    now = time.monotonic()
    if _ssm_cache_loaded_at > 0 and (now - _ssm_cache_loaded_at) < _CACHE_TTL_SECONDS:
        return _ssm_cache

    normalized_prefix = "/" + prefix.strip("/")
    loaded: dict[str, str] = {}
    try:
        if _ssm_client_override is not None:
            client = _ssm_client_override
        else:
            import boto3  # type: ignore[import-untyped]

            client = boto3.client("ssm")

        next_token: str | None = None
        while True:
            kwargs: dict[str, Any] = {
                "Path": normalized_prefix,
                "Recursive": False,
                "WithDecryption": True,
            }
            if next_token:
                kwargs["NextToken"] = next_token

            resp = client.get_parameters_by_path(**kwargs)
            for param in resp.get("Parameters", []):
                name = str(param.get("Name", ""))
                key = name.rsplit("/", 1)[-1]
                value = str(param.get("Value", "")).strip()
                if key:
                    loaded[key] = value

            next_token = resp.get("NextToken")
            if not next_token:
                break

        _ssm_cache = loaded
        _ssm_cache_loaded_at = now
    except Exception as exc:
        logger.warning("SSM Parameter Store load skipped (%s): %s", normalized_prefix, exc)
        # Keep any previously cached values; avoid hammering SSM on repeated failures
        _ssm_cache_loaded_at = now

    return _ssm_cache


def get_setting(key: str, default: str = "") -> str:
    """Resolve a configuration value from env var -> SSM Parameter Store -> default."""
    env_val = os.environ.get(key, "").strip()
    if env_val:
        return env_val

    prefix = os.environ.get("SSM_PARAM_PREFIX", "").strip()
    if prefix:
        params = _load_ssm_parameters(prefix)
        ssm_val = params.get(key, "").strip()
        if ssm_val:
            return ssm_val

    return default


def get_signing_secret() -> str:
    """Secret key used to sign per-user dashboard URLs (reuses LINE_CHANNEL_SECRET)."""
    secret = get_setting("LEDGER_SIGNING_SECRET") or get_setting("LINE_CHANNEL_SECRET")
    if secret:
        return secret
    if os.environ.get("USE_SQLITE") == "1":
        return "local-dev-signing-secret"
    return ""


def sign_ledger(ledger_id: str) -> str:
    """Create a 32-hex-char (128-bit) HMAC-SHA256 signature binding a ledger_id."""
    secret = get_signing_secret()
    cleaned = (ledger_id or "").strip()
    if not secret or not cleaned:
        return ""
    digest = hmac.new(
        secret.encode("utf-8"),
        f"ledger:{cleaned}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest[:32]


def verify_ledger_signature(ledger_id: str, sig: str) -> bool:
    """Verify that sig matches ledger_id using constant-time comparison."""
    cleaned_id = (ledger_id or "").strip()
    cleaned_sig = (sig or "").strip().lower()
    if not cleaned_id or not cleaned_sig:
        return False
    expected = sign_ledger(cleaned_id)
    if not expected:
        return False
    return hmac.compare_digest(expected, cleaned_sig)
