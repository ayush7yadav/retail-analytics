"""
load_to_db.py
=============
Loads cleaned sales data into a star-schema SQLite database.

Schema (star model):
  Fact    : fact_sales
  Dims    : dim_product, dim_region, dim_date, dim_customer

Also creates analytical views for common queries.

Author: Portfolio Project — Data Engineering Demo
"""

import sqlite3
import pandas as pd
import numpy as np
import logging
from pathlib import Path

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

DB_PATH  = "../data/retail_analytics.db"
CSV_PATH = "../data/processed/sales_clean.csv"


# ─── Schema DDL ───────────────────────────────────────────────────────────────

DDL_STATEMENTS = """
-- ── Dimension: Products ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_product (
    product_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    product_name TEXT NOT NULL,
    category     TEXT NOT NULL,
    UNIQUE(product_name, category)
);

-- ── Dimension: Regions ───────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_region (
    region_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    region_name TEXT NOT NULL UNIQUE
);

-- ── Dimension: Date ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_date (
    date_id     TEXT PRIMARY KEY,   -- "YYYY-MM-DD"
    full_date   TEXT,
    year        INTEGER,
    quarter     TEXT,
    month       INTEGER,
    month_label TEXT,
    month_key   TEXT,
    week        INTEGER,
    day_of_week TEXT
);

-- ── Dimension: Customers ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_customer (
    customer_id TEXT PRIMARY KEY
);

-- ── Fact: Sales ───────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS fact_sales (
    sale_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT    NOT NULL UNIQUE,
    date_id        TEXT    REFERENCES dim_date(date_id),
    product_id     INTEGER REFERENCES dim_product(product_id),
    region_id      INTEGER REFERENCES dim_region(region_id),
    customer_id    TEXT    REFERENCES dim_customer(customer_id),
    quantity       INTEGER,
    unit_price     REAL,
    discount_pct   REAL,
    discount_amount REAL,
    revenue        REAL,
    cost           REAL,
    profit         REAL,
    profit_margin  REAL,
    revenue_per_unit REAL,
    mom_growth_pct REAL,
    is_outlier     INTEGER   -- 0/1 boolean
);

-- ── Analytical Views ─────────────────────────────────────────────────────────
CREATE VIEW IF NOT EXISTS v_monthly_revenue AS
    SELECT
        d.year,
        d.month_key,
        d.month_label,
        SUM(f.revenue)       AS total_revenue,
        SUM(f.profit)        AS total_profit,
        SUM(f.quantity)      AS total_units,
        COUNT(*)             AS transactions,
        AVG(f.profit_margin) AS avg_margin
    FROM fact_sales f
    JOIN dim_date d ON f.date_id = d.date_id
    GROUP BY d.month_key
    ORDER BY d.month_key;

CREATE VIEW IF NOT EXISTS v_region_performance AS
    SELECT
        r.region_name,
        SUM(f.revenue)       AS total_revenue,
        SUM(f.profit)        AS total_profit,
        SUM(f.quantity)      AS total_units,
        COUNT(*)             AS transactions,
        AVG(f.profit_margin) AS avg_margin
    FROM fact_sales f
    JOIN dim_region r ON f.region_id = r.region_id
    GROUP BY r.region_name
    ORDER BY total_revenue DESC;

CREATE VIEW IF NOT EXISTS v_category_performance AS
    SELECT
        p.category,
        SUM(f.revenue)       AS total_revenue,
        SUM(f.profit)        AS total_profit,
        SUM(f.quantity)      AS total_units,
        COUNT(*)             AS transactions,
        AVG(f.profit_margin) AS avg_margin,
        AVG(f.discount_pct)  AS avg_discount
    FROM fact_sales f
    JOIN dim_product p ON f.product_id = p.product_id
    GROUP BY p.category
    ORDER BY total_revenue DESC;

CREATE VIEW IF NOT EXISTS v_top_products AS
    SELECT
        p.product_name,
        p.category,
        SUM(f.revenue)       AS total_revenue,
        SUM(f.profit)        AS total_profit,
        SUM(f.quantity)      AS total_units,
        AVG(f.profit_margin) AS avg_margin
    FROM fact_sales f
    JOIN dim_product p ON f.product_id = p.product_id
    GROUP BY p.product_name
    ORDER BY total_revenue DESC
    LIMIT 20;
"""


def create_schema(conn: sqlite3.Connection):
    """Run DDL statements to create tables and views."""
    cursor = conn.cursor()
    for stmt in DDL_STATEMENTS.split(";"):
        stmt = stmt.strip()
        if stmt:
            cursor.execute(stmt)
    conn.commit()
    log.info("Schema created (tables + views).")


def upsert_dimensions(conn: sqlite3.Connection, df: pd.DataFrame):
    """Populate dimension tables and return lookup maps."""
    cur = conn.cursor()

    # dim_product
    products = df[["product", "category"]].drop_duplicates()
    cur.executemany(
        "INSERT OR IGNORE INTO dim_product (product_name, category) VALUES (?, ?)",
        products.itertuples(index=False),
    )

    # dim_region
    regions = df["region"].unique()
    cur.executemany(
        "INSERT OR IGNORE INTO dim_region (region_name) VALUES (?)",
        [(r,) for r in regions],
    )

    # dim_date
    date_cols = ["date", "year", "quarter", "month", "month_label", "month_key", "week", "day_of_week"]
    dates = df[date_cols].drop_duplicates(subset="date").copy()
    dates["date_id"] = dates["date"].astype(str)
    dates["full_date"] = dates["date"].astype(str)
    for _, row in dates.iterrows():
        cur.execute(
            """INSERT OR IGNORE INTO dim_date
               (date_id, full_date, year, quarter, month, month_label, month_key, week, day_of_week)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (row.date_id, row.full_date, row.year, row.quarter,
             row.month, row.month_label, row.month_key, row.week, row.day_of_week),
        )

    # dim_customer
    customers = df["customer_id"].unique()
    cur.executemany(
        "INSERT OR IGNORE INTO dim_customer (customer_id) VALUES (?)",
        [(c,) for c in customers],
    )

    conn.commit()
    log.info("Dimension tables populated.")

    # Build lookup maps
    prod_map   = {(r[0], r[1]): r[2] for r in cur.execute("SELECT product_name, category, product_id FROM dim_product")}
    region_map = {r[0]: r[1] for r in cur.execute("SELECT region_name, region_id FROM dim_region")}
    return prod_map, region_map


def load_facts(conn: sqlite3.Connection, df: pd.DataFrame, prod_map: dict, region_map: dict):
    """Insert fact_sales rows in batches of 1,000."""
    cur     = conn.cursor()
    records = []

    for _, row in df.iterrows():
        pid = prod_map.get((row["product"], row["category"]))
        rid = region_map.get(row["region"])
        records.append((
            row["transaction_id"],
            str(row["date"])[:10],
            pid, rid,
            row["customer_id"],
            int(row["quantity"]),
            float(row["unit_price"]),
            float(row["discount_pct"]),
            float(row["discount_amount"]),
            float(row["revenue"]),
            float(row["cost"]),
            float(row["profit"]),
            float(row["profit_margin"]),
            float(row["revenue_per_unit"]),
            float(row["mom_growth_pct"]) if not pd.isna(row["mom_growth_pct"]) else None,
            int(row["is_outlier"]),
        ))

    # Batch insert
    BATCH = 1_000
    for i in range(0, len(records), BATCH):
        cur.executemany(
            """INSERT OR IGNORE INTO fact_sales
               (transaction_id, date_id, product_id, region_id, customer_id,
                quantity, unit_price, discount_pct, discount_amount, revenue, cost,
                profit, profit_margin, revenue_per_unit, mom_growth_pct, is_outlier)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            records[i:i+BATCH],
        )
    conn.commit()
    log.info(f"Loaded {len(records):,} rows into fact_sales.")


def run_sample_queries(conn: sqlite3.Connection):
    """Run and display sample analytical queries."""
    log.info("\n── Sample Analytical Queries ────────────────────")

    queries = {
        "Revenue by Region": "SELECT * FROM v_region_performance",
        "Monthly Revenue (last 6)": (
            "SELECT month_label, total_revenue, total_profit, avg_margin "
            "FROM v_monthly_revenue ORDER BY month_key DESC LIMIT 6"
        ),
        "Top 5 Categories": (
            "SELECT category, total_revenue, avg_margin "
            "FROM v_category_performance LIMIT 5"
        ),
    }

    for title, sql in queries.items():
        df = pd.read_sql_query(sql, conn)
        log.info(f"\n  ▶ {title}\n{df.to_string(index=False)}")


def run_load_pipeline(csv_path: str = CSV_PATH, db_path: str = DB_PATH):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(csv_path, parse_dates=["date"])

    log.info(f"Connecting to SQLite → {db_path}")
    conn = sqlite3.connect(db_path)

    try:
        create_schema(conn)
        prod_map, region_map = upsert_dimensions(conn, df)
        load_facts(conn, df, prod_map, region_map)
        run_sample_queries(conn)
        log.info(f"\n✅  Database load complete → {db_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    run_load_pipeline()
