"""Load versioned prompt artifacts from prompts/."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def prompt_version() -> str:
    return os.environ.get("PROMPT_VERSION", "v1")


@lru_cache(maxsize=32)
def load_prompt(name: str, version: str | None = None) -> str:
    ver = version or prompt_version()
    path = ROOT / "prompts" / ver / name
    if not path.exists():
        raise FileNotFoundError(f"Prompt not found: {path}")
    return path.read_text(encoding="utf-8")
