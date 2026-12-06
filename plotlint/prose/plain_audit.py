"""Provider-agnostic LLM judgment audit for plain-spoken prose criteria."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from typing import Any

DEFAULT_MODELS: dict[str, str] = {
    "anthropic": "claude-sonnet-4-20250514",
    "gemini": "gemini-2.5-flash",
    "openai": "gpt-4o-mini",
    "ollama": "llama3.2",
}

DEFAULT_BASE_URLS: dict[str, str] = {
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "openai": "https://api.openai.com",
    "ollama": "http://127.0.0.1:11434",
}

_API_KEY_ENV: dict[str, tuple[str, ...]] = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
    "ollama": (),
}

SYSTEM_RUBRIC = (
    "You are a prose craft editor auditing fiction against plain-spoken standards.\n"
    "Check every passage for four specific defects:\n"
    "1. overwriting — inflated, purple, or redundant phrasing where plain words are sharper.\n"
    "2. tell-dont-show — naming an emotion, motive, or summary judgment instead of concrete action.\n"
    "3. dead-metaphor — tired figurative language, cliché analogies, or inanimate agency.\n"
    "4. unearned-summary — sweeping narrator conclusions or teaser promises not grounded on the page.\n\n"
    "Respond ONLY with valid JSON matching this schema:\n"
    '{"findings": [{"line": <1-based int>, "category": "<overwriting|tell-dont-show|dead-metaphor|unearned-summary>", '
    '"excerpt": "<short quote>", "reason": "<brief explanation>", "suggestion": "<plain rewrite>"}]}'
)


def _resolve_api_key(provider: str, api_key: str | None) -> str | None:
    if api_key is not None and api_key.strip():
        return api_key.strip()
    for env_name in _API_KEY_ENV.get(provider, ()):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    return None


def _number_lines(text: str) -> str:
    return "\n".join(f"{i}: {line}" for i, line in enumerate(text.splitlines(), 1))


def _build_request(
    provider: str,
    model: str,
    text: str,
    api_key: str | None,
    base_url: str | None,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    base = (base_url or DEFAULT_BASE_URLS[provider]).rstrip("/")
    user_prompt = f"Audit the following prose lines:\n\n{_number_lines(text)}"

    if provider == "anthropic":
        url = f"{base}/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key or "",
            "anthropic-version": "2023-06-01",
        }
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": 2048,
            "system": SYSTEM_RUBRIC,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        return url, headers, payload

    if provider == "gemini":
        qkey = urllib.parse.quote(api_key or "", safe="")
        url = f"{base}/v1beta/models/{model}:generateContent?key={qkey}"
        headers = {"Content-Type": "application/json"}
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": f"{SYSTEM_RUBRIC}\n\n{user_prompt}"},
                    ]
                }
            ]
        }
        return url, headers, payload

    if provider == "openai":
        url = f"{base}/v1/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key or ''}",
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_RUBRIC},
                {"role": "user", "content": user_prompt},
            ],
        }
        return url, headers, payload

    if provider == "ollama":
        url = f"{base}/api/generate"
        headers = {"Content-Type": "application/json"}
        payload = {
            "model": model,
            "prompt": f"{SYSTEM_RUBRIC}\n\n{user_prompt}",
            "stream": False,
        }
        return url, headers, payload

    raise ValueError(f"Unsupported provider: {provider}")


def _extract_provider_text(provider: str, response_data: dict[str, Any]) -> str:
    if provider == "anthropic":
        blocks = response_data.get("content") or []
        parts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        if parts:
            return "\n".join(parts)
        if blocks and isinstance(blocks[0], dict):
            return str(blocks[0].get("text", ""))
        return ""

    if provider == "gemini":
        cands = response_data.get("candidates") or []
        if cands and isinstance(cands[0], dict):
            content = cands[0].get("content") or {}
            parts = content.get("parts") or []
            return "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
        return ""

    if provider == "openai":
        choices = response_data.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            return str(msg.get("content", ""))
        return ""

    if provider == "ollama":
        return str(response_data.get("response", ""))

    return ""


def _parse_findings(raw_text: str) -> list[dict[str, Any]]:
    cleaned = raw_text.strip()
    if not cleaned:
        return []

    # Strip optional markdown code fences.
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        items = parsed.get("findings", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        findings: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            findings.append({
                "line": int(item.get("line", 0)) if str(item.get("line", "")).isdigit() else 0,
                "category": str(item.get("category", "overwriting")).strip().lower(),
                "excerpt": str(item.get("excerpt", "")).strip(),
                "reason": str(item.get("reason", "")).strip(),
                "suggestion": str(item.get("suggestion", "")).strip(),
            })
        return findings
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    # Fallback line parser if model answered in plain-text bullet or numbered lines.
    fallback: list[dict[str, Any]] = []
    for ln in raw_text.splitlines():
        m = re.match(
            r"^\s*(?:[-*]\s*)?(?:L|Line\s*)?(\d+)\s*[:.\-]\s*(?:\[([^\]]+)\]\s*)?(.+)$",
            ln.strip(),
            re.IGNORECASE,
        )
        if m:
            fallback.append({
                "line": int(m.group(1)),
                "category": (m.group(2) or "general").strip().lower(),
                "excerpt": "",
                "reason": m.group(3).strip(),
                "suggestion": "",
            })
    return fallback


def audit_prose(
    text: str,
    *,
    provider: str = "ollama",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    """Audit prose via anthropic, gemini, openai, or ollama using Python stdlib HTTP."""
    prov = provider.strip().lower()
    if prov not in DEFAULT_MODELS:
        return {
            "ok": False,
            "status": "error",
            "provider": prov,
            "model": model,
            "error": f"Unsupported provider '{provider}'. Expected one of: anthropic, gemini, openai, ollama.",
            "findings": [],
            "summary": {"total_findings": 0, "by_category": {}},
            "raw_response": None,
        }

    resolved_model = model or DEFAULT_MODELS[prov]
    resolved_key = _resolve_api_key(prov, api_key)

    if prov in {"anthropic", "gemini", "openai"} and not resolved_key:
        env_hints = " or ".join(_API_KEY_ENV[prov])
        return {
            "ok": False,
            "status": "error",
            "provider": prov,
            "model": resolved_model,
            "error": f"Missing API key for provider '{prov}'. Pass api_key or set {env_hints}.",
            "findings": [],
            "summary": {"total_findings": 0, "by_category": {}},
            "raw_response": None,
        }

    if not text.strip():
        return {
            "ok": True,
            "status": "ok",
            "provider": prov,
            "model": resolved_model,
            "error": None,
            "findings": [],
            "summary": {"total_findings": 0, "by_category": {}},
            "raw_response": "",
        }

    url, headers, payload = _build_request(prov, resolved_model, text, resolved_key, base_url)
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
        resp_json = json.loads(raw_bytes.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        return {
            "ok": False,
            "status": "error",
            "provider": prov,
            "model": resolved_model,
            "error": f"HTTP {exc.code} from {prov}: {err_body or exc.reason}",
            "findings": [],
            "summary": {"total_findings": 0, "by_category": {}},
            "raw_response": None,
        }
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "status": "error",
            "provider": prov,
            "model": resolved_model,
            "error": f"Request to {prov} failed: {exc}",
            "findings": [],
            "summary": {"total_findings": 0, "by_category": {}},
            "raw_response": None,
        }

    raw_text = _extract_provider_text(prov, resp_json)
    findings = _parse_findings(raw_text)
    counts = dict(Counter(f["category"] for f in findings))

    return {
        "ok": True,
        "status": "ok",
        "provider": prov,
        "model": resolved_model,
        "error": None,
        "findings": findings,
        "summary": {
            "total_findings": len(findings),
            "by_category": counts,
        },
        "raw_response": raw_text,
    }
