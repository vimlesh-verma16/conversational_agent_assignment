#!/usr/bin/env python3
"""Load official data/CSV/*.xlsx into Postgres, then optionally scale sensor_reading."""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path

import pandas as pd
import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "CSV"

TABLE_ORDER = [
    "farmer",
    "plot",
    "crop_cycle",
    "sensor_reading",
    "advisory",
    "field_agent",
    "field_visit",
]

TRUNCATE_ORDER = [
    "field_visit",
    "advisory",
    "sensor_reading",
    "crop_cycle",
    "plot",
    "field_agent",
    "farmer",
]


def database_url() -> str:
    return os.environ.get(
        "DATABASE_URL",
        "postgresql://agri:agri@localhost:5432/agri",
    )


def load_xlsx(name: str) -> pd.DataFrame:
    path = DATA_DIR / f"{name}.xlsx"
    if not path.exists():
        raise FileNotFoundError(f"Missing seed file: {path}")
    df = pd.read_excel(path)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def ensure_schema(conn: psycopg.Connection) -> None:
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    readonly = (ROOT / "db" / "init-readonly.sql").read_text(encoding="utf-8")
    chat_history = (ROOT / "db" / "chat_history.sql").read_text(encoding="utf-8")
    with conn.cursor() as cur:
        # pgcrypto / gen_random_uuid on Postgres 13+ is in pgcatalog; ensure extension if needed
        cur.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')
        cur.execute(
            """
            SELECT COUNT(*) FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'farmer'
            """
        )
        exists = cur.fetchone()[0] > 0
        if not exists:
            cur.execute(schema)
        cur.execute(readonly)
        cur.execute(chat_history)
        # History tables: SELECT for readonly (optional visibility); no INSERT/UPDATE
        try:
            cur.execute("GRANT SELECT ON chat_session, chat_turn TO app_readonly")
            cur.execute("GRANT SELECT ON SEQUENCE chat_turn_id_seq TO app_readonly")
        except Exception:
            pass
    conn.commit()


def truncate_all(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        tables = ", ".join(TRUNCATE_ORDER)
        cur.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
    conn.commit()


def insert_dataframe(conn: psycopg.Connection, table: str, df: pd.DataFrame) -> None:
    if df.empty:
        return
    cols = list(df.columns)
    placeholders = ", ".join(["%s"] * len(cols))
    col_sql = ", ".join(cols)
    sql = f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})"
    rows = []
    for record in df.itertuples(index=False, name=None):
        row = []
        for v in record:
            if pd.isna(v):
                row.append(None)
            elif hasattr(v, "to_pydatetime"):
                row.append(v.to_pydatetime())
            elif isinstance(v, (pd.Timestamp,)):
                row.append(v.to_pydatetime())
            else:
                # pandas may give numpy bools / ints
                if type(v).__name__ in {"bool_", "int64", "float64"}:
                    row.append(v.item() if hasattr(v, "item") else v)
                else:
                    row.append(v)
        rows.append(tuple(row))
    with conn.cursor() as cur:
        cur.executemany(sql, rows)
    conn.commit()
    print(f"  loaded {table}: {len(rows)} rows")


def scale_sensor_readings(conn: psycopg.Connection, target: int) -> None:
    if target <= 0:
        return
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT COUNT(*) AS n FROM sensor_reading")
        current = int(cur.fetchone()["n"])
        if current >= target:
            print(f"  sensor_reading already at {current} (>= {target}), skip scale")
            return
        cur.execute("SELECT id FROM plot ORDER BY id")
        plot_ids = [r["id"] for r in cur.fetchall()]
        cur.execute(
            """
            SELECT reading_type, MIN(value) AS vmin, MAX(value) AS vmax
            FROM sensor_reading GROUP BY reading_type
            """
        )
        type_stats = list(cur.fetchall())
        cur.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM sensor_reading")
        next_id = int(cur.fetchone()["max_id"]) + 1

    rng = random.Random(42)
    reading_types = [t["reading_type"] for t in type_stats] or [
        "soil_moisture",
        "temperature",
        "rainfall",
        "humidity",
    ]
    ranges = {
        t["reading_type"]: (float(t["vmin"]), float(t["vmax"])) for t in type_stats
    }
    for rt in reading_types:
        ranges.setdefault(rt, (0.0, 100.0))

    need = target - current
    print(f"  scaling sensor_reading: +{need} rows (target {target})")
    batch_size = 20_000
    from datetime import datetime, timedelta

    base_time = datetime(2023, 1, 1)
    inserted = 0
    while inserted < need:
        batch = min(batch_size, need - inserted)
        rows = []
        for i in range(batch):
            pid = plot_ids[rng.randrange(len(plot_ids))]
            rt = reading_types[rng.randrange(len(reading_types))]
            lo, hi = ranges[rt]
            val = round(rng.uniform(lo, hi), 4)
            ts = base_time + timedelta(minutes=rng.randrange(0, 60 * 24 * 900))
            rows.append((next_id + i, pid, rt, val, ts))
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO sensor_reading (id, plot_id, reading_type, value, recorded_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                rows,
            )
        conn.commit()
        next_id += batch
        inserted += batch
        print(f"    … {current + inserted}/{target}")


def apply_readonly_grants(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_readonly")
    conn.commit()


def main() -> int:
    target = int(os.environ.get("SENSOR_TARGET_ROWS", "2000000"))
    print(f"Connecting to {database_url().split('@')[-1]} …")
    with psycopg.connect(database_url()) as conn:
        ensure_schema(conn)
        print("Truncating tables…")
        truncate_all(conn)
        print(f"Loading xlsx from {DATA_DIR}")
        for table in TABLE_ORDER:
            df = load_xlsx(table)
            insert_dataframe(conn, table, df)
        scale_sensor_readings(conn, target)
        apply_readonly_grants(conn)
    print("Seed complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
