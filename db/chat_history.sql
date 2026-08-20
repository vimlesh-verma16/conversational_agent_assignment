-- Chat session / turn history (writable by agri owner; not for app_readonly DML).

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS chat_session (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     TEXT NOT NULL,
    title       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chat_session_user_updated
    ON chat_session (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_turn (
    id                BIGSERIAL PRIMARY KEY,
    session_id        UUID NOT NULL REFERENCES chat_session(id) ON DELETE CASCADE,
    turn_index        INT NOT NULL,
    user_input        TEXT NOT NULL,
    assistant_message TEXT,
    sql_text          TEXT,
    status            TEXT NOT NULL,
    intent            TEXT,
    result_columns    JSONB,
    result_rows       JSONB,
    state_snapshot    JSONB,
    latency_ms        DOUBLE PRECISION,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (session_id, turn_index)
);

CREATE INDEX IF NOT EXISTS idx_chat_turn_session
    ON chat_turn (session_id, turn_index);
