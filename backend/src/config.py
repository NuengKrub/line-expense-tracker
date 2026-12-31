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
_MISSING_RETRY_COOLDOWN = 10.0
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


def _get_ssm_client() -> Any:
    if _ssm_client_override is not None:
        return _ssm_client_override
    import boto3  # type: ignore[import-untyped]

    return boto3.client("ssm")


def _load_ssm_parameters(prefix: str, *, force_refresh: bool = False) -> dict[str, str]:
    global _ssm_cache, _ssm_cache_loaded_at

    now = time.monotonic()
    elapsed = now - _ssm_cache_loaded_at
    if _ssm_cache_loaded_at > 0:
        if not force_refresh and elapsed < _CACHE_TTL_SECONDS:
            return _ssm_cache
        if force_refresh and elapsed < _MISSING_RETRY_COOLDOWN:
            return _ssm_cache

    normalized_prefix = "/" + prefix.strip("/") + "/"
    loaded: dict[str, str] = {}
    try:
        client = _get_ssm_client()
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
        logger.warning("SSM GetParametersByPath failed (%s): %s", normalized_prefix, exc)
        _ssm_cache_loaded_at = now

    return _ssm_cache


def _get_single_ssm_param(prefix: str, key: str) -> str:
    """Direct GetParameter fallback for a single key if path listing did not include it."""
    param_name = "/" + prefix.strip("/") + "/" + key
    try:
        client = _get_ssm_client()
        if not hasattr(client, "get_parameter"):
            return ""
        resp = client.get_parameter(Name=param_name, WithDecryption=True)
        val = str((resp.get("Parameter") or {}).get("Value") or "").strip()
        if val:
            _ssm_cache[key] = val
        return val
    except Exception as exc:
        logger.warning("SSM GetParameter fallback failed (%s): %s", param_name, exc)
        return ""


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

        # Key missing from cache (e.g. newly added GEMINI_API_KEY): retry once after cooldown
        params = _load_ssm_parameters(prefix, force_refresh=True)
        ssm_val = params.get(key, "").strip()
        if ssm_val:
            return ssm_val

        # Final fallback to direct GetParameter for this exact key
        direct_val = _get_single_ssm_param(prefix, key)
        if direct_val:
            return direct_val

    return default


def get_signing_secret() -> str:
    """Secret key used to sign per-user dashboard URLs (reuses LINE_CHANNEL_SECRET)."""
    secret = os.environ.get("LEDGER_SIGNING_SECRET", "").strip() or get_setting("LINE_CHANNEL_SECRET")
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
