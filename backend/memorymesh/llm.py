"""Thin Claude wrapper: structured-JSON calls with graceful offline fallback."""
from __future__ import annotations

import json
import os
from typing import Optional

import anthropic

MODEL = os.environ.get("MEMORYMESH_MODEL", "claude-opus-5-5")

_client: Optional[anthropic.Anthropic] = None
_disabled_reason: Optional[str] = None


def client() -> Optional[anthropic.Anthropic]:
    global _client, _disabled_reason
    if os.environ.get("MEMORYMESH_OFFLINE") == "1":
        _disabled_reason = "offline mode (MEMORYMESH_OFFLINE=1)"
        return None
    if _client is None and _disabled_reason is None:
        has_creds = any(os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")) \
            or os.path.isdir(os.path.expanduser("~/.config/anthropic"))
        if not has_creds:
            _disabled_reason = "no credentials: set ANTHROPIC_API_KEY or run `ant auth login`"
            return None
        try:
            _client = anthropic.Anthropic()  # ANTHROPIC_API_KEY or an `ant auth login` profile
        except Exception as e:  # no credentials configured
            _disabled_reason = f"no credentials ({e.__class__.__name__})"
    return _client


def status() -> dict:
    c = client()
    return {"enabled": c is not None, "model": MODEL if c else None, "reason": _disabled_reason}


def json_call(system: str, user: str, schema: dict, effort: str = "low", max_tokens: int = 4000) -> Optional[dict]:
    """One Claude call constrained to `schema`. Returns None if the LLM is unavailable or fails."""
    global _client, _disabled_reason
    c = client()
    if c is None:
        return None
    try:
        resp = c.beta.messages.create(
            model=MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            # Server-side fallback: if a request is declined, the API retries on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIStatusError as e:
        print(f"[llm] API error {e.status_code}: {e.message}")
        return None
    except anthropic.APIConnectionError as e:
        print(f"[llm] connection error: {e}")
        return None
    except TypeError as e:  # SDK could not resolve any credentials
        _client, _disabled_reason = None, f"no usable credentials ({e})"
        print(f"[llm] disabled: {e}")
        return None
    if resp.stop_reason == "refusal":
        print("[llm] request declined")
        return None
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        print("[llm] invalid JSON in response")
        return None
