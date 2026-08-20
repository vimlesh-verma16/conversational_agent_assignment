"""Ollama LLM client."""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx


@dataclass
class LLMResponse:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class LLMClient:
    def __init__(
        self,
        host: str | None = None,
        model: str | None = None,
        timeout: float = 180.0,
    ) -> None:
        self.host = (host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip(
            "/"
        )
        self.model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
        self.timeout = timeout

    def complete(
        self,
        *,
        system: str,
        user: str,
        temperature: float | None = None,
    ) -> str:
        return self.complete_detailed(
            system=system, user=user, temperature=temperature
        ).text

    def complete_detailed(
        self,
        *,
        system: str,
        user: str,
        temperature: float | None = None,
    ) -> LLMResponse:
        if temperature is None:
            temperature = float(os.environ.get("LLM_TEMPERATURE", "0"))
        payload = {
            "model": self.model,
            "stream": False,
            "options": {
                "temperature": temperature,
                "seed": 42,
            },
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.host}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
        message = data.get("message") or {}
        text = message.get("content") or data.get("response") or ""
        return LLMResponse(
            text=text,
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            total_tokens=int(data.get("prompt_eval_count") or 0)
            + int(data.get("eval_count") or 0),
        )
