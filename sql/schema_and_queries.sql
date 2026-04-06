-- ============================================================
--  RETAIL ANALYTICS — SQL SCRIPTS
--  Database: SQLite 3 (compatible with PostgreSQL with minor edits)
--  Schema: Star model (1 fact + 4 dimensions + views)
-- ============================================================


-- ╔══════════════════════════════════════════════════════════╗
-- ║  SECTION 1 — SCHEMA CREATION                            ║
-- ╚══════════════════════════════════════════════════════════╝

-- ── Dimension: Products ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_product (
    product_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    product_name TEXT    NOT NULL,
    category     TEXT    NOT NULL,
    UNIQUE(product_name, category)
);

-- ── Dimension: Regions (Canadian provinces) ──────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_region (
    region_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    region_name TEXT    NOT NULL UNIQUE
);

-- ── Dimension: Date ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_date (
    date_id     TEXT    PRIMARY KEY,   -- "YYYY-MM-DD"
    full_date   TEXT,
    year        INTEGER,
    quarter     TEXT,                  -- "Q1" … "Q4"
    month       INTEGER,
    month_label TEXT,                  -- "Jan 2022"
    month_key   TEXT,                  -- "2022-01"
    week        INTEGER,
    day_of_week TEXT
);

-- ── Dimension: Customers ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_customer (
    customer_id TEXT PRIMARY KEY
);

-- ── Fact Table: Sales ─────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS fact_sales (
    sale_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id   TEXT    NOT NULL UNIQUE,
    date_id          TEXT    REFERENCES dim_date(date_id),
    product_id       INTEGER REFERENCES dim_product(product_id),
    region_id        INTEGER REFERENCES dim_region(region_id),
    customer_id      TEXT    REFERENCES dim_customer(customer_id),
    quantity         INTEGER,
    unit_price       REAL,
    discount_pct     REAL,
    discount_amount  REAL,
    revenue          REAL,
    cost             REAL,
    profit           REAL,
    profit_margin    REAL,
    revenue_per_unit REAL,
    mom_growth_pct   REAL,
    is_outlier       INTEGER   -- 0 / 1
);

-- Performance indexes
CREATE INDEX IF NOT EXISTS idx_sales_date     ON fact_sales(date_id);
CREATE INDEX IF NOT EXISTS idx_sales_region   ON fact_sales(region_id);
CREATE INDEX IF NOT EXISTS idx_sales_product  ON fact_sales(product_id);
CREATE INDEX IF NOT EXISTS idx_sales_customer ON fact_sales(customer_id);


-- ╔══════════════════════════════════════════════════════════╗
-- ║  SECTION 2 — ANALYTICAL VIEWS                           ║
-- ╚══════════════════════════════════════════════════════════╝

-- Monthly revenue + profit trend
CREATE VIEW IF NOT EXISTS v_monthly_revenue AS
    SELECT
        d.year,
        d.month_key,
        d.month_label,
        ROUND(SUM(f.revenue), 2)       AS total_revenue,
        ROUND(SUM(f.profit),  2)       AS total_profit,
        SUM(f.quantity)                AS total_units,
        COUNT(*)                       AS transactions,
        ROUND(AVG(f.profit_margin), 2) AS avg_margin
    FROM fact_sales f
    JOIN dim_date d ON f.date_id = d.date_id
    GROUP BY d.month_key
    ORDER BY d.month_key;

-- Regional performance overview
CREATE VIEW IF NOT EXISTS v_region_performance AS
    SELECT
        r.region_name,
        ROUND(SUM(f.revenue), 2)       AS total_revenue,
        ROUND(SUM(f.profit),  2)       AS total_profit,
        SUM(f.quantity)                AS total_units,
        COUNT(*)                       AS transactions,
        ROUND(AVG(f.profit_margin), 2) AS avg_margin,
        ROUND(AVG(f.discount_pct)  * 100, 2) AS avg_discount_pct
    FROM fact_sales f
    JOIN dim_region r ON f.region_id = r.region_id
    GROUP BY r.region_name
    ORDER BY total_revenue DESC;

-- Category-level metrics
CREATE VIEW IF NOT EXISTS v_category_performance AS
    SELECT
        p.category,
        ROUND(SUM(f.revenue), 2)       AS total_revenue,
        ROUND(SUM(f.profit),  2)       AS total_profit,
        SUM(f.quantity)                AS total_units,
        COUNT(*)                       AS transactions,
        ROUND(AVG(f.profit_margin), 2) AS avg_margin,
        ROUND(AVG(f.discount_pct)  * 100, 2) AS avg_discount_pct
    FROM fact_sales f
    JOIN dim_product p ON f.product_id = p.product_id
    GROUP BY p.category
    ORDER BY total_revenue DESC;

-- Top 20 products by revenue
CREATE VIEW IF NOT EXISTS v_top_products AS
    SELECT
        p.product_name,
        p.category,
        ROUND(SUM(f.revenue), 2)       AS total_revenue,
        ROUND(SUM(f.profit),  2)       AS total_profit,
        SUM(f.quantity)                AS total_units,
        ROUND(AVG(f.profit_margin), 2) AS avg_margin
    FROM fact_sales f
    JOIN dim_product p ON f.product_id = p.product_id
    GROUP BY p.product_name, p.category
    ORDER BY total_revenue DESC
    LIMIT 20;


-- ╔══════════════════════════════════════════════════════════╗
-- ║  SECTION 3 — SAMPLE ANALYTICAL QUERIES                  ║
-- ╚══════════════════════════════════════════════════════════╝

-- Q1: Total revenue, profit, and margin (all time)
SELECT
    ROUND(SUM(revenue), 2)       AS total_revenue,
    ROUND(SUM(profit),  2)       AS total_profit,
    ROUND(SUM(profit) / SUM(revenue) * 100, 2) AS overall_margin_pct,
    COUNT(*)                     AS total_transactions,
    SUM(quantity)                AS total_units_sold
FROM fact_sales;


-- Q2: Revenue by region (ranked)
SELECT
    r.region_name,
    ROUND(SUM(f.revenue), 2) AS revenue,
    ROUND(SUM(f.revenue) * 100.0 / (SELECT SUM(revenue) FROM fact_sales), 2) AS revenue_share_pct
FROM fact_sales f
JOIN dim_region r ON f.region_id = r.region_id
GROUP BY r.region_name
ORDER BY revenue DESC;


-- Q3: Year-over-Year revenue growth
SELECT
    d.year,
    ROUND(SUM(f.revenue), 2) AS revenue,
    ROUND(
        (SUM(f.revenue) - LAG(SUM(f.revenue)) OVER (ORDER BY d.year))
        / LAG(SUM(f.revenue)) OVER (ORDER BY d.year) * 100,
    2) AS yoy_growth_pct
FROM fact_sales f
JOIN dim_date d ON f.date_id = d.date_id
GROUP BY d.year
ORDER BY d.year;


-- Q4: Best month historically
SELECT month_label, total_revenue, total_profit, transactions
FROM v_monthly_revenue
ORDER BY total_revenue DESC
LIMIT 1;


-- Q5: Seasonal quarterly breakdown (averaged across years)
SELECT
    d.quarter,
    ROUND(AVG(quarterly_rev), 2) AS avg_quarterly_revenue
FROM (
    SELECT d2.year, d2.quarter, SUM(f2.revenue) AS quarterly_rev
    FROM fact_sales f2
    JOIN dim_date d2 ON f2.date_id = d2.date_id
    GROUP BY d2.year, d2.quarter
) sub
JOIN dim_date d ON sub.quarter = d.quarter
GROUP BY d.quarter
ORDER BY d.quarter;


-- Q6: Top 5 products by profit margin
SELECT
    p.product_name,
    p.category,
    ROUND(AVG(f.profit_margin), 2) AS avg_margin_pct,
    ROUND(SUM(f.revenue), 2)       AS total_revenue
FROM fact_sales f
JOIN dim_product p ON f.product_id = p.product_id
GROUP BY p.product_name, p.category
HAVING COUNT(*) > 10
ORDER BY avg_margin_pct DESC
LIMIT 5;


-- Q7: Monthly revenue growth rate (MoM)
SELECT
    month_label,
    total_revenue,
    ROUND(
        (total_revenue - LAG(total_revenue) OVER (ORDER BY month_key))
        / LAG(total_revenue) OVER (ORDER BY month_key) * 100,
    2) AS mom_growth_pct
FROM v_monthly_revenue;


-- Q8: Region × Category revenue heatmap data
SELECT
    r.region_name,
    p.category,
    ROUND(SUM(f.revenue), 2) AS revenue
FROM fact_sales f
JOIN dim_region  r ON f.region_id  = r.region_id
JOIN dim_product p ON f.product_id = p.product_id
GROUP BY r.region_name, p.category
ORDER BY r.region_name, revenue DESC;


-- Q9: Customer purchase frequency (top 10 customers)
SELECT
    customer_id,
    COUNT(*)              AS purchase_count,
    ROUND(SUM(revenue), 2) AS lifetime_value,
    ROUND(AVG(revenue), 2) AS avg_order_value
FROM fact_sales
GROUP BY customer_id
ORDER BY lifetime_value DESC
LIMIT 10;


-- Q10: Discount effectiveness — revenue lift at different discount bands
SELECT
    CASE
        WHEN discount_pct = 0         THEN '0% (No Discount)'
        WHEN discount_pct < 0.10      THEN '1–9%'
        WHEN discount_pct < 0.20      THEN '10–19%'
        WHEN discount_pct < 0.30      THEN '20–29%'
        ELSE '30%+'
    END AS discount_band,
    COUNT(*)                       AS transactions,
    ROUND(AVG(revenue), 2)         AS avg_revenue,
    ROUND(AVG(profit_margin), 2)   AS avg_margin_pct,
    ROUND(SUM(revenue), 2)         AS total_revenue
FROM fact_sales
GROUP BY discount_band
ORDER BY avg_revenue DESC;
