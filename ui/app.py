"""Streamlit chat UI with Postgres-backed session history."""

from __future__ import annotations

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
from src.history.store import (
    append_turn,
    create_session,
    list_sessions,
    load_turns,
    restore_agent_state,
)


def new_agent() -> Agent:
    return Agent(
        llm=LLMClient(),
        use_llm_intent=os.environ.get("USE_LLM_INTENT", "0") == "1",
    )


def get_agent() -> Agent:
    if "agent" not in st.session_state:
        st.session_state.agent = new_agent()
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


def start_new_chat() -> None:
    st.session_state.agent = new_agent()
    st.session_state.messages = []
    st.session_state.chat_session_id = None
    st.session_state.turn_count_db = 0


def load_session_into_ui(session_id: str) -> None:
    turns = load_turns(session_id)
    messages = []
    for t in turns:
        rows = []
        if t.result_rows:
            rows = [tuple(r) for r in t.result_rows]
        messages.append(
            {
                "user": t.user_input,
                "status": t.status,
                "message": t.assistant_message or "",
                "sql": t.sql_text,
                "columns": t.result_columns or [],
                "rows": rows,
                "retries": 0,
            }
        )
    st.session_state.messages = messages
    st.session_state.chat_session_id = session_id
    st.session_state.turn_count_db = len(turns)
    agent = new_agent()
    if turns and turns[-1].state_snapshot:
        restore_agent_state(agent.state, turns[-1].state_snapshot)
    st.session_state.agent = agent


def ensure_session(user_id: str, first_question: str) -> str:
    sid = st.session_state.get("chat_session_id")
    if sid:
        return sid
    sid = create_session(user_id, title=first_question[:120])
    st.session_state.chat_session_id = sid
    st.session_state.turn_count_db = 0
    return sid


def persist_turn(user_id: str, prompt: str, result) -> None:
    try:
        sid = ensure_session(user_id, prompt)
        idx = append_turn(
            sid,
            user_input=prompt,
            assistant_message=result.message,
            sql_text=result.sql,
            status=result.status,
            intent=result.intent,
            result_columns=result.columns,
            result_rows=result.rows,
            state_snapshot=result.state_snapshot,
            latency_ms=result.latency_ms,
        )
        st.session_state.turn_count_db = idx
    except Exception as exc:  # noqa: BLE001
        st.warning(f"Could not save chat history: {exc}")


def render_message(item: dict) -> None:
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
            if len(item["rows"]) == 0 and item["status"] in {"ok", "retried"}:
                st.warning("Query succeeded but returned no rows.")
            elif item["rows"]:
                df = pd.DataFrame(item["rows"], columns=item["columns"])
                st.dataframe(df, use_container_width=True)
        if item.get("error_detail"):
            st.error(item["error_detail"])


def main() -> None:
    st.set_page_config(page_title="Agri Text-to-SQL", layout="wide")
    st.title("Conversational Text-to-SQL")
    st.caption(
        f"Local model: `{os.environ.get('OLLAMA_MODEL', 'qwen2.5-coder:7b')}` via Ollama"
    )

    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "chat_session_id" not in st.session_state:
        st.session_state.chat_session_id = None
    if "turn_count_db" not in st.session_state:
        st.session_state.turn_count_db = 0

    agent = get_agent()

    with st.sidebar:
        st.header("User & sessions")
        user_id = st.text_input("User ID", value=st.session_state.get("user_id", "local"))
        st.session_state.user_id = user_id.strip() or "local"

        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("New chat", use_container_width=True):
                start_new_chat()
                st.rerun()
        with col_b:
            if st.button("Reset", use_container_width=True):
                start_new_chat()
                st.rerun()

        sid = st.session_state.get("chat_session_id")
        st.caption(f"Session: `{sid or '(none yet)'}`")

        st.subheader("History")
        try:
            sessions = list_sessions(st.session_state.user_id)
        except Exception as exc:  # noqa: BLE001
            st.error(f"History unavailable: {exc}")
            st.caption("Run `python db/seed.py` to create chat tables.")
            sessions = []

        for s in sessions:
            label = (s.title or "Untitled")[:40]
            active = sid == s.id
            btn_label = f"{'▶ ' if active else ''}{label}"
            if st.button(btn_label, key=f"sess_{s.id}", use_container_width=True):
                load_session_into_ui(s.id)
                st.rerun()

        st.divider()
        st.header("Conversation state")
        st.code(agent.state.to_json(), language="json")
        st.divider()
        st.markdown(
            f"**Ollama:** `{os.environ.get('OLLAMA_HOST', 'http://localhost:11434')}`"
        )
        st.markdown(
            f"**DB (SQL):** `{os.environ.get('READONLY_DATABASE_URL', '')}`"
        )
        st.markdown(
            f"**DB (history):** `{os.environ.get('DATABASE_URL', '')}`"
        )

    if not st.session_state.messages:
        st.info(
            "Ask a question about farmers, plots, yields, sensors, advisories, or field agents. "
            "Turns are saved to Postgres under your User ID."
        )

    for item in st.session_state.messages:
        render_message(item)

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
                    err_item = {
                        "user": prompt,
                        "status": "error",
                        "message": str(exc),
                        "sql": None,
                        "columns": [],
                        "rows": [],
                        "retries": 0,
                    }
                    st.session_state.messages.append(err_item)
                    try:
                        sid = ensure_session(st.session_state.user_id, prompt)
                        append_turn(
                            sid,
                            user_input=prompt,
                            assistant_message=str(exc),
                            sql_text=None,
                            status="error",
                            state_snapshot=agent.state.snapshot(),
                        )
                    except Exception:  # noqa: BLE001
                        pass
                    return

            st.markdown(status_badge(result.status))
            st.write(result.message)
            if result.sql:
                with st.expander("Generated SQL", expanded=True):
                    st.code(result.sql, language="sql")
            if result.retries:
                st.caption(f"Retries: {result.retries}")
            if result.status in {"ok", "retried"}:
                if result.rows:
                    df = pd.DataFrame(result.rows, columns=result.columns)
                    st.dataframe(df, use_container_width=True)
                else:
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
            persist_turn(st.session_state.user_id, prompt, result)


if __name__ == "__main__":
    main()
