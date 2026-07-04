"""Build the bundled demo workspace: a broken orders pipeline.

The scenario: an upstream vendor feed added a `discount_pct` column and began
sending "N/A" in `unit_price` for comped orders. The nightly load into
`orders` fails on a type check. The failing log's final traceback points at
the insert, but the root cause is upstream schema drift in `raw_orders` —
the agent has to inspect the data to find it.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

DEMO_DIR = Path.home() / ".pipeline-doctor-demo"

FAILING_LOG = """\
2026-07-03 02:00:01 INFO  [orders_nightly] run 2026-07-03 starting (job_id=orders_nightly-8841)
2026-07-03 02:00:02 INFO  [extract] pulling vendor feed acme_orders_20260702.csv (14 columns, 5000 rows)
2026-07-03 02:00:04 INFO  [extract] loaded 5000 rows into raw_orders
2026-07-03 02:00:04 INFO  [validate] row count OK (5000 >= threshold 4500)
2026-07-03 02:00:05 INFO  [transform] building stg_orders
2026-07-03 02:00:06 WARN  [transform] 14 source columns, 13 mapped — unmapped: discount_pct
2026-07-03 02:00:07 INFO  [load] inserting into orders
2026-07-03 02:00:08 ERROR [load] step failed after 3187 rows
Traceback (most recent call last):
  File "jobs/orders_nightly.py", line 141, in load
    cur.execute(INSERT_SQL, row)
sqlite3.IntegrityError: CHECK constraint failed: unit_price > 0
2026-07-03 02:00:08 ERROR [orders_nightly] run FAILED (job_id=orders_nightly-8841)
"""

PASSING_LOG = """\
2026-07-02 02:00:01 INFO  [orders_nightly] run 2026-07-02 starting (job_id=orders_nightly-8792)
2026-07-02 02:00:02 INFO  [extract] pulling vendor feed acme_orders_20260701.csv (13 columns, 4912 rows)
2026-07-02 02:00:04 INFO  [extract] loaded 4912 rows into raw_orders
2026-07-02 02:00:04 INFO  [validate] row count OK (4912 >= threshold 4500)
2026-07-02 02:00:05 INFO  [transform] building stg_orders
2026-07-02 02:00:07 INFO  [load] inserted 4912 rows into orders
2026-07-02 02:00:07 INFO  [orders_nightly] run SUCCEEDED (job_id=orders_nightly-8792)
"""


def build(base: Path = DEMO_DIR) -> Path:
    logs = base / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "orders_nightly_2026-07-02.log").write_text(PASSING_LOG)
    (logs / "orders_nightly_2026-07-03.log").write_text(FAILING_LOG)

    db = base / "warehouse.db"
    db.unlink(missing_ok=True)
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE raw_orders (
            order_id TEXT, customer_id TEXT, order_date TEXT,
            sku TEXT, quantity TEXT, unit_price TEXT, discount_pct TEXT,
            currency TEXT, channel TEXT, region TEXT,
            ship_date TEXT, status TEXT, updated_at TEXT, _loaded_at TEXT
        );
        CREATE TABLE orders (
            order_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL,
            order_date TEXT NOT NULL, sku TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL CHECK (unit_price > 0),
            currency TEXT NOT NULL, channel TEXT, region TEXT,
            ship_date TEXT, status TEXT NOT NULL, updated_at TEXT
        );
        """
    )
    # Normal rows, plus comped orders where the vendor now sends 'N/A'.
    rows = []
    for i in range(1, 5001):
        price = "N/A" if i % 400 == 0 else f"{(i % 90) + 9.99:.2f}"
        discount = "100" if price == "N/A" else "0"
        rows.append((
            f"ORD-{20260702}-{i:05d}", f"C{i % 800:04d}", "2026-07-02",
            f"SKU-{i % 120:03d}", str(i % 5 + 1), price, discount,
            "USD", "web" if i % 3 else "retail", "us-west",
            None, "comped" if price == "N/A" else "paid",
            "2026-07-02T23:58:00", "2026-07-03T02:00:04",
        ))
    conn.executemany(
        "INSERT INTO raw_orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows
    )
    # The partial load that succeeded before the failure.
    conn.execute(
        """
        INSERT INTO orders
        SELECT order_id, customer_id, order_date, sku,
               CAST(quantity AS INTEGER), CAST(unit_price AS REAL),
               currency, channel, region, ship_date, status, updated_at
        FROM raw_orders
        WHERE CAST(SUBSTR(order_id, -5) AS INTEGER) <= 3187
          AND unit_price != 'N/A'
        """
    )
    conn.commit()
    conn.close()
    return base
