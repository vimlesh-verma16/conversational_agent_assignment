#!/usr/bin/env python3
"""
Ask the text-to-SQL agent from the terminal.

Examples:
  python scripts/ask.py "How many farmers are in Belgaum?"
  python scripts/ask.py --chat
  python scripts/ask.py --no-llm-intent "Average yield in Mandya for rabi"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from src.agent.llm import LLMClient
from src.agent.orchestrator import Agent


def print_turn(result) -> None:
    print(f"\nStatus: {result.status}  |  intent: {result.intent}  |  {result.latency_ms:.0f} ms")
    print(f"Message: {result.message}")
    if result.retries:
        print(f"Retries: {result.retries}")
    if result.sql:
        print("\nSQL:")
        print(result.sql)
    if result.columns and result.rows is not None:
        print(f"\nRows ({len(result.rows)}):")
        # header
        print(" | ".join(result.columns))
        print("-" * 60)
        for row in result.rows[:50]:
            print(" | ".join("" if c is None else str(c) for c in row))
        if len(result.rows) > 50:
            print(f"... ({len(result.rows) - 50} more rows)")
    print(f"\nTokens: prompt={result.prompt_tokens} completion={result.completion_tokens}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Query the agri text-to-SQL agent")
    parser.add_argument(
        "question",
        nargs="?",
        help="Natural language question (omit with --chat)",
    )
    parser.add_argument(
        "--chat",
        action="store_true",
        help="Interactive multi-turn session (type quit to exit)",
    )
    parser.add_argument(
        "--no-llm-intent",
        action="store_true",
        help="Use heuristic intent only (faster, more deterministic)",
    )
    parser.add_argument(
        "--show-state",
        action="store_true",
        help="Print conversation state after each turn",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b"),
        help="Ollama model name",
    )
    args = parser.parse_args()

    if not args.chat and not args.question:
        parser.error("Provide a question or use --chat")

    print(f"Ollama: {os.environ.get('OLLAMA_HOST', 'http://localhost:11434')}")
    print(f"Model:  {args.model}")
    print(f"DB:     {os.environ.get('READONLY_DATABASE_URL') or os.environ.get('DATABASE_URL')}")
    print("-" * 60)

    agent = Agent(
        llm=LLMClient(model=args.model),
        use_llm_intent=not args.no_llm_intent,
    )

    if args.chat:
        print("Multi-turn chat. Commands: /reset  /state  /quit")
        while True:
            try:
                q = input("\nYou> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not q:
                continue
            if q.lower() in {"/quit", "quit", "exit", "q"}:
                break
            if q.lower() == "/reset":
                agent.reset()
                print("Conversation reset.")
                continue
            if q.lower() == "/state":
                print(agent.state.to_json())
                continue
            print("Thinking (local LLM)…")
            result = agent.handle(q)
            print_turn(result)
            if args.show_state or True:
                if args.show_state:
                    print("\nState:")
                    print(json.dumps(result.state_snapshot, indent=2, default=str))
        return 0

    print(f"Question: {args.question}")
    print("Thinking (local LLM)…")
    result = agent.handle(args.question)
    print_turn(result)
    if args.show_state:
        print("\nState:")
        print(json.dumps(result.state_snapshot, indent=2, default=str))

    if result.status in {"error"}:
        return 2
    if result.status == "refused":
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
