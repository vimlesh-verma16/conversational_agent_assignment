"""One-off smoke test for chat history tables."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
from db.seed import database_url, ensure_schema
from src.history.store import append_turn, create_session, list_sessions, load_turns

with psycopg.connect(database_url()) as conn:
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('chat_session'), to_regclass('chat_turn')")
        print("tables:", cur.fetchone())

sid = create_session("test_user", "hello")
append_turn(
    sid,
    user_input="How many farmers?",
    assistant_message="ok",
    sql_text="SELECT 1",
    status="ok",
    result_columns=["n"],
    result_rows=[(1,)],
    state_snapshot={"turn_count": 1},
)
print("sid:", sid)
print("n_sessions:", len(list_sessions("test_user")))
print("n_turns:", len(load_turns(sid)))
print("PASS")
