#!/usr/bin/env python3
"""Smoke-test Ollama: tags + short chat. Exit 0 if OK."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
TIMEOUT = float(os.environ.get("OLLAMA_SMOKE_TIMEOUT", "300"))


def main() -> int:
    print(f"Host:  {HOST}")
    print(f"Model: {MODEL}")
    print(f"Timeout: {TIMEOUT:.0f}s")
    print("-" * 40)

    with httpx.Client(timeout=TIMEOUT) as client:
        # 1) API up?
        try:
            r = client.get(f"{HOST}/api/tags")
            r.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL: cannot reach Ollama at {HOST}")
            print(f"  {exc}")
            print("  Tip: docker compose ps   OR   ollama serve")
            return 1

        models = [m.get("name") for m in r.json().get("models", [])]
        print(f"OK: API reachable ({len(models)} model(s))")
        for name in models:
            print(f"  - {name}")

        if MODEL not in models and not any(MODEL in (n or "") for n in models):
            print(f"FAIL: model '{MODEL}' not found. Pull it:")
            print(f"  ollama pull {MODEL}")
            print("  or wait for docker service ollama-init to finish")
            return 1
        print(f"OK: model '{MODEL}' is present")

        # 2) Short chat (first call may load weights — can take minutes on CPU)
        print("Sending short chat (first load may be slow on CPU)…")
        payload = {
            "model": MODEL,
            "stream": False,
            "options": {"temperature": 0, "num_predict": 16, "seed": 42},
            "messages": [
                {"role": "user", "content": "Reply with exactly one word: PONG"}
            ],
        }
        t0 = time.perf_counter()
        try:
            resp = client.post(f"{HOST}/api/chat", json=payload)
            resp.raise_for_status()
        except httpx.ReadTimeout:
            print("FAIL: chat timed out")
            print("  Model is likely still loading into RAM (CPU). Wait and retry.")
            print("  Check: docker logs prep-ollama-1 --tail 50")
            return 1
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL: chat error: {exc}")
            return 1

        elapsed = time.perf_counter() - t0
        data = resp.json()
        text = (data.get("message") or {}).get("content") or data.get("response") or ""
        text = text.strip()
        print(f"OK: chat answered in {elapsed:.1f}s")
        print(f"Response: {text!r}")
        if data.get("prompt_eval_count") is not None:
            print(
                f"Tokens: prompt={data.get('prompt_eval_count')} "
                f"completion={data.get('eval_count')}"
            )

        if not text:
            print("FAIL: empty response")
            return 1

    print("-" * 40)
    print("PASS: Ollama is working.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
