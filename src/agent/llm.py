"""Ollama LLM client — tuned for low latency on local 7B models."""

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
        timeout: float | None = None,
    ) -> None:
        self.host = (host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip(
            "/"
        )
        self.model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
        self.timeout = float(
            timeout if timeout is not None else os.environ.get("OLLAMA_TIMEOUT", "300")
        )
        # Cap context + generation — biggest win after skipping extra LLM calls
        self.num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", "4096"))
        self.num_predict = int(os.environ.get("OLLAMA_NUM_PREDICT", "256"))
        self.keep_alive = os.environ.get("OLLAMA_KEEP_ALIVE", "30m")
        # Reuse TCP connection to Ollama
        self._client = httpx.Client(timeout=self.timeout)

    def close(self) -> None:
        self._client.close()

    def complete(
        self,
        *,
        system: str,
        user: str,
        temperature: float | None = None,
        num_predict: int | None = None,
    ) -> str:
        return self.complete_detailed(
            system=system,
            user=user,
            temperature=temperature,
            num_predict=num_predict,
        ).text

    def complete_detailed(
        self,
        *,
        system: str,
        user: str,
        temperature: float | None = None,
        num_predict: int | None = None,
    ) -> LLMResponse:
        if temperature is None:
            temperature = float(os.environ.get("LLM_TEMPERATURE", "0"))
        predict = num_predict if num_predict is not None else self.num_predict
        payload = {
            "model": self.model,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": temperature,
                "seed": 42,
                "num_ctx": self.num_ctx,
                "num_predict": predict,
                # Prefer fewer threads thrashing on small laptops if set
                **(
                    {"num_thread": int(os.environ["OLLAMA_NUM_THREAD"])}
                    if os.environ.get("OLLAMA_NUM_THREAD")
                    else {}
                ),
            },
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        resp = self._client.post(f"{self.host}/api/chat", json=payload)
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
