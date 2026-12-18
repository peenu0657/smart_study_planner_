"""Minimal async client for Groq's OpenAI-compatible chat API (JSON mode)."""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

import httpx

log = logging.getLogger("groq")
BASE_URL = "https://api.groq.com/openai/v1"


class GroqError(RuntimeError):
    pass


def api_key() -> str:
    return os.getenv("GROQ_API_KEY", "").strip()


def model_name() -> str:
    return os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()


def is_configured() -> bool:
    return bool(api_key())


def _extract_json(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


async def chat_json(system: str, user: str, temperature: float = 0.3, max_tokens: int = 4000) -> dict[str, Any]:
    """Send one chat request and return the parsed JSON object. Raises GroqError on any failure."""
    if not is_configured():
        raise GroqError("GROQ_API_KEY is not set")
    payload = {
        "model": model_name(),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    if "gpt-oss" in payload["model"]:
        # Reasoning model: keep thinking short so the answer fits and the UI stays snappy.
        payload["reasoning_effort"] = os.getenv("GROQ_REASONING_EFFORT", "low")
    headers = {"Authorization": f"Bearer {api_key()}"}
    last_err = "unknown error"
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30) as client:
        for attempt in range(2):  # one retry for rate limits / transient errors
            try:
                r = await client.post("/chat/completions", json=payload, headers=headers)
            except httpx.HTTPError as exc:
                last_err = f"network error: {exc}"
                continue
            if r.status_code == 200:
                content = r.json()["choices"][0]["message"]["content"]
                try:
                    return _extract_json(content)
                except (json.JSONDecodeError, TypeError) as exc:
                    last_err = f"model returned invalid JSON: {exc}"
                    continue
            last_err = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code not in (429, 500, 502, 503, 504):
                break
    log.warning("Groq call failed: %s", last_err)
    raise GroqError(last_err)


async def check_model() -> dict[str, Any]:
    """Ask Groq whether the key works and the configured model exists."""
    if not is_configured():
        return {"ok": False, "error": "GROQ_API_KEY is not set"}
    try:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=15) as client:
            r = await client.get("/models", headers={"Authorization": f"Bearer {api_key()}"})
        if r.status_code != 200:
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
        ids = sorted(m["id"] for m in r.json().get("data", []))
        return {"ok": model_name() in ids, "model": model_name(), "available_models": ids}
    except httpx.HTTPError as exc:
        return {"ok": False, "error": str(exc)}
