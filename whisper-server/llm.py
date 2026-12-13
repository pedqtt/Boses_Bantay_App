"""
Shared Ollama client for the extraction and summarization endpoints.

WHY OLLAMA AND A 3B MODEL
─────────────────────────
The pilot box has 8GB of VRAM and Whisper large-v3 already occupies roughly
1.5-2.0 GB of it. That leaves room for a ~2.2 GB quantized 3B model, not a 7B.

The tempting inverse trade (drop Whisper to `medium`, run a 7B extractor) is
the wrong one: the transcript is the legally authoritative record of what the
complainant said, while extraction errors get caught by the resident on a
confirmation screen before anything is submitted. Transcription quality is
therefore worth more per gigabyte than extraction quality.

Extraction is also among the easiest things to ask a small model to do. It is
mostly span identification - find the proper noun, find the time expression -
rather than reasoning, and the JSON schema below is enforced by constrained
decoding rather than by hoping the model complies with a prompt.

Transcription, extraction, and summarization are sequential by nature (there
is no transcript to extract from until Whisper finishes), so they never
contend for VRAM within a single request. `keep_alive` is kept short so the
model releases memory between filings.
"""

import json
import os
from typing import Any

import requests

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b-instruct-q4_K_M")
# Short by design - see the module docstring. Long enough that a resident
# moving between chunks doesn't pay a reload each time, short enough that the
# GPU is free again well before the next filing.
OLLAMA_KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "2m")
OLLAMA_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", "60"))


class LlmUnavailable(Exception):
    """Raised when Ollama can't be reached or returns something unusable.

    Callers are expected to treat this as "no result" rather than as an
    error worth surfacing: the mobile app degrades to plain recordings and
    the officer sees the raw statement, which is no worse than the paper
    process this replaces. A filing must never fail because a model was
    down.
    """


def is_configured() -> bool:
    """Cheap liveness probe used by /health so the app can report status
    without waiting on a real generation."""
    try:
        res = requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        return res.status_code == 200
    except requests.RequestException:
        return False


def generate_json(system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
    """
    Runs a single constrained generation and returns parsed JSON.

    `schema` is passed to Ollama's structured-output `format` parameter, which
    constrains decoding to tokens that can still produce a schema-valid
    document. That matters more than usual here: Tagalog is not a headline
    language for any small open model, so content quality varies - but
    malformed output that breaks the parser is ruled out by construction
    rather than left to prompt compliance.
    """
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "system": system,
        "stream": False,
        "format": schema,
        "keep_alive": OLLAMA_KEEP_ALIVE,
        "options": {
            # Deterministic. This is an extraction task with a single correct
            # answer, not a creative one - sampling variance here would mean
            # the same recording yields different blotter fields on a retry.
            "temperature": 0,
            "num_predict": 512,
        },
    }

    try:
        res = requests.post(
            f"{OLLAMA_URL}/api/generate", json=payload, timeout=OLLAMA_TIMEOUT
        )
    except requests.RequestException as exc:
        raise LlmUnavailable(f"Ollama unreachable at {OLLAMA_URL}: {exc}") from exc

    if res.status_code != 200:
        raise LlmUnavailable(f"Ollama returned {res.status_code}: {res.text[:200]}")

    try:
        body = res.json()
        return json.loads(body.get("response", "{}"))
    except (ValueError, KeyError) as exc:
        raise LlmUnavailable(f"Unparseable Ollama response: {exc}") from exc


def model_id() -> str:
    """Recorded on every generated brief so an audit later can tell which
    model produced a given summary, even after the deployed model changes."""
    return OLLAMA_MODEL
