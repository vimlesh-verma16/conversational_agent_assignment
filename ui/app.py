"""Streamlit chat UI for the text-to-SQL agent."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from src.agent.llm import LLMClient
from src.agent.orchestrator import Agent


def get_agent() -> Agent:
    if "agent" not in st.session_state:
        st.session_state.agent = Agent(
            llm=LLMClient(),
            use_llm_intent=os.environ.get("USE_LLM_INTENT", "1") == "1",
        )
    return st.session_state.agent


def status_badge(status: str) -> str:
    colors = {
        "ok": "🟢",
        "retried": "🟡",
        "refused": "🔴",
        "clarify": "🔵",
        "error": "🟠",
    }
    return f"{colors.get(status, '⚪')} `{status}`"


def main() -> None:
    st.set_page_config(page_title="Agri Text-to-SQL", layout="wide")
    st.title("Conversational Text-to-SQL")
    st.caption(
        f"Local model: `{os.environ.get('OLLAMA_MODEL', 'qwen2.5-coder:7b')}` via Ollama"
    )

    agent = get_agent()

    with st.sidebar:
        st.header("Conversation state")
        st.code(agent.state.to_json(), language="json")
        if st.button("Reset conversation"):
            agent.reset()
            st.session_state.messages = []
            st.rerun()
        st.divider()
        st.markdown(
            f"**Ollama:** `{os.environ.get('OLLAMA_HOST', 'http://localhost:11434')}`"
        )
        st.markdown(
            f"**DB:** `{os.environ.get('READONLY_DATABASE_URL', os.environ.get('DATABASE_URL', ''))}`"
        )

    if "messages" not in st.session_state:
        st.session_state.messages = []

    if not st.session_state.messages:
        st.info("Ask a question about farmers, plots, yields, sensors, advisories, or field agents.")

    for item in st.session_state.messages:
        with st.chat_message("user"):
            st.write(item["user"])
        with st.chat_message("assistant"):
            st.markdown(status_badge(item["status"]))
            st.write(item["message"])
            if item.get("sql"):
                with st.expander("Generated SQL", expanded=True):
                    st.code(item["sql"], language="sql")
            if item.get("retries"):
                st.caption(f"Retries: {item['retries']}")
            if item.get("columns") is not None and item.get("rows") is not None:
                if len(item["rows"]) == 0 and item["status"] == "ok":
                    st.warning("Query succeeded but returned no rows.")
                elif item["rows"]:
                    df = pd.DataFrame(item["rows"], columns=item["columns"])
                    st.dataframe(df, use_container_width=True)
            if item.get("error_detail"):
                st.error(item["error_detail"])

    prompt = st.chat_input("Ask in plain English…")
    if prompt:
        with st.chat_message("user"):
            st.write(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Thinking (local LLM)…"):
                try:
                    result = agent.handle(prompt)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Agent error: {exc}")
                    st.session_state.messages.append(
                        {
                            "user": prompt,
                            "status": "error",
                            "message": str(exc),
                            "sql": None,
                            "columns": [],
                            "rows": [],
                            "retries": 0,
                        }
                    )
                    return

            st.markdown(status_badge(result.status))
            st.write(result.message)
            if result.sql:
                with st.expander("Generated SQL", expanded=True):
                    st.code(result.sql, language="sql")
            if result.retries:
                st.caption(f"Retries: {result.retries}")
            if result.status == "ok" or result.status == "retried":
                if result.rows:
                    df = pd.DataFrame(result.rows, columns=result.columns)
                    st.dataframe(df, use_container_width=True)
                elif result.status in {"ok", "retried"}:
                    st.warning("Query succeeded but returned no rows.")
            st.caption(
                f"Latency: {result.latency_ms:.0f} ms · tokens "
                f"{result.prompt_tokens}+{result.completion_tokens}"
            )
            st.session_state.messages.append(
                {
                    "user": prompt,
                    "status": result.status,
                    "message": result.message,
                    "sql": result.sql,
                    "columns": result.columns,
                    "rows": result.rows,
                    "retries": result.retries,
                }
            )


if __name__ == "__main__":
    main()
