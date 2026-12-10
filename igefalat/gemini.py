"""Minimal standalone Gemini REST call mirroring Textus's ``app.generate_text`` path.

``app.py`` is a Streamlit script, so offline tools cannot call
``generate_text`` directly. This mirrors the same conventions instead:
key source (``GEMINI_API_KEY`` env -> project ``.streamlit/secrets.toml``),
model id (``app.LOCKED_MODEL``), payload shape of ``app._build_payload``
(``system_bundle`` + FELADAT block, no brevity directive) and the 429/5xx
retry policy. The usage metadata is returned for token accounting.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import requests

from igefalat import ROOT

MODEL = "gemini-2.5-flash"  # == app.LOCKED_MODEL ("mély elemzés" tier)
TIMEOUT_S = 120
MAX_RETRIES = 3
RETRY_BASE_S = 10


def load_api_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if key:
        return key
    path = ROOT / ".streamlit" / "secrets.toml"
    if path.is_file():
        import tomllib

        with path.open("rb") as fh:
            return str(tomllib.load(fh).get("GEMINI_API_KEY") or "").strip()
    return ""


def build_payload(task: str, system_bundle: str, *, temperature: float, max_output_tokens: int) -> dict:
    final_prompt = "\n\n".join([
        system_bundle.strip(),
        "==================================================\nFELADAT\n"
        "==================================================\n\n" + task + "\n",
    ])
    return {
        "contents": [{"parts": [{"text": final_prompt}]}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_output_tokens},
    }


@dataclass
class GeminiResult:
    text: str
    finish_reason: str
    usage: dict
    latency_ms: int
    model: str
    model_version: str = ""


def generate(task: str, system_bundle: str, *, temperature: float = 0.4, max_output_tokens: int = 8192,
             model: str = MODEL) -> GeminiResult:
    key = load_api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = build_payload(task, system_bundle, temperature=temperature, max_output_tokens=max_output_tokens)
    last = None
    for attempt in range(MAX_RETRIES):
        start = time.time()
        resp = requests.post(url, headers={"Content-Type": "application/json", "x-goog-api-key": key},
                             json=payload, timeout=TIMEOUT_S)
        latency = int((time.time() - start) * 1000)
        if resp.status_code == 200:
            data = resp.json()
            cand = data["candidates"][0]
            text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []) if isinstance(p, dict))
            return GeminiResult(text, cand.get("finishReason", ""), data.get("usageMetadata", {}), latency, model,
                                data.get("modelVersion", ""))
        last = f"HTTP {resp.status_code}: {resp.text[:300]}"
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_BASE_S * (2 ** attempt))
            continue
        break
    raise RuntimeError(last)
