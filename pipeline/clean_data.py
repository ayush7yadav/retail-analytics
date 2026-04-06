"""
clean_data.py
=============
Cleans raw sales data and engineers business-critical features.

Transformations:
  1. Drop true duplicates
  2. Impute / drop missing values (with logging)
  3. Fix negative quantities (data-entry errors)
  4. Parse & normalise date columns
  5. Derive: profit, profit_margin, month_label, year, quarter, week
  6. Compute MoM revenue growth per region × category
  7. Flag outliers (IQR method) without dropping them

Author: Portfolio Project — Data Engineering Demo
"""

import pandas as pd
import numpy as np
import os
import logging
from pathlib import Path

# ─── Logging setup ────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 1 — LOAD
# ═══════════════════════════════════════════════════════════════════════════════

def load_raw(path: str) -> pd.DataFrame:
    """Load raw CSV and report shape."""
    df = pd.read_csv(path)
    log.info(f"Loaded {len(df):,} rows × {len(df.columns)} columns from {path}")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 2 — DEDUPLICATION
# ═══════════════════════════════════════════════════════════════════════════════

def drop_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """Remove exact-duplicate rows (same transaction_id)."""
    before = len(df)
    df = df.drop_duplicates(subset="transaction_id", keep="first")
    dropped = before - len(df)
    log.info(f"Deduplication: removed {dropped} duplicate rows.")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 3 — MISSING VALUES
# ═══════════════════════════════════════════════════════════════════════════════

def handle_missing(df: pd.DataFrame) -> pd.DataFrame:
    """
    Strategy:
      - revenue NULL  → recompute from unit_price × quantity × (1 – discount)
      - region  NULL  → impute 'Unknown' (retain record, tag for review)
      - remaining NULLs → drop row (defensive)
    """
    # --- Revenue: recompute when missing ---
    mask_rev = df["revenue"].isna()
    df.loc[mask_rev, "revenue"] = (
        df.loc[mask_rev, "unit_price"]
        * df.loc[mask_rev, "quantity"]
        * (1 - df.loc[mask_rev, "discount_pct"])
    ).round(2)
    log.info(f"Imputed {mask_rev.sum()} missing revenue values (formula-derived).")

    # --- Region: label unknowns ---
    mask_reg = df["region"].isna()
    df.loc[mask_reg, "region"] = "Unknown"
    log.info(f"Imputed {mask_reg.sum()} missing region values → 'Unknown'.")

    # --- Drop any remaining NULLs ---
    before = len(df)
    df = df.dropna()
    log.info(f"Dropped {before - len(df)} rows with unresolvable nulls.")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 4 — DATA QUALITY FIXES
# ═══════════════════════════════════════════════════════════════════════════════

def fix_anomalies(df: pd.DataFrame) -> pd.DataFrame:
    """
    Fix known data-entry errors:
      - Negative quantity → take absolute value
      - Revenue < 0      → recompute
      - unit_price ≤ 0   → drop (cannot derive correct value)
    """
    # Fix negative quantities
    neg_qty = df["quantity"] < 0
    df.loc[neg_qty, "quantity"] = df.loc[neg_qty, "quantity"].abs()
    log.info(f"Fixed {neg_qty.sum()} negative quantity values.")

    # Drop rows with zero or negative unit_price
    before = len(df)
    df = df[df["unit_price"] > 0]
    log.info(f"Dropped {before - len(df)} rows with invalid unit_price.")

    # Fix negative revenue
    neg_rev = df["revenue"] < 0
    df.loc[neg_rev, "revenue"] = (
        df.loc[neg_rev, "unit_price"]
        * df.loc[neg_rev, "quantity"]
        * (1 - df.loc[neg_rev, "discount_pct"])
    ).round(2)
    log.info(f"Recomputed {neg_rev.sum()} negative revenue values.")

    return df


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 5 — DATE NORMALISATION
# ═══════════════════════════════════════════════════════════════════════════════

def parse_dates(df: pd.DataFrame) -> pd.DataFrame:
    """Parse date strings and extract temporal features."""
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    invalid = df["date"].isna().sum()
    if invalid:
        log.warning(f"Dropped {invalid} rows with unparseable dates.")
        df = df.dropna(subset=["date"])

    df["year"]        = df["date"].dt.year
    df["quarter"]     = df["date"].dt.quarter.map({1:"Q1", 2:"Q2", 3:"Q3", 4:"Q4"})
    df["month"]       = df["date"].dt.month
    df["month_label"] = df["date"].dt.strftime("%b %Y")    # "Jan 2022"
    df["month_key"]   = df["date"].dt.to_period("M").astype(str)  # "2022-01"
    df["week"]        = df["date"].dt.isocalendar().week.astype(int)
    df["day_of_week"] = df["date"].dt.day_name()

    log.info("Date features extracted: year, quarter, month, week, day_of_week.")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 6 — FEATURE ENGINEERING
# ═══════════════════════════════════════════════════════════════════════════════

def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Derive key business metrics:
      - profit          = revenue − cost
      - profit_margin   = profit / revenue  (%)
      - discount_amount = unit_price × quantity × discount_pct
      - revenue_per_unit= revenue / quantity
    """
    df["profit"]         = (df["revenue"] - df["cost"]).round(2)
    df["profit_margin"]  = (df["profit"] / df["revenue"] * 100).round(2)
    df["discount_amount"]= (df["unit_price"] * df["quantity"] * df["discount_pct"]).round(2)
    df["revenue_per_unit"]= (df["revenue"] / df["quantity"]).round(2)

    log.info("Engineered features: profit, profit_margin, discount_amount, revenue_per_unit.")
    return df


def compute_growth_rates(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute Month-over-Month (MoM) revenue growth at the overall level.
    Adds column: mom_growth_pct
    """
    monthly = (
        df.groupby("month_key")["revenue"]
        .sum()
        .sort_index()
        .reset_index()
        .rename(columns={"revenue": "monthly_revenue"})
    )
    monthly["mom_growth_pct"] = monthly["monthly_revenue"].pct_change().mul(100).round(2)

    # Merge back to main df
    df = df.merge(monthly[["month_key", "mom_growth_pct"]], on="month_key", how="left")
    log.info("Computed Month-over-Month (MoM) growth rates.")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 7 — OUTLIER FLAGGING  (IQR method — flag, don't drop)
# ═══════════════════════════════════════════════════════════════════════════════

def flag_outliers(df: pd.DataFrame, col: str = "revenue") -> pd.DataFrame:
    """Flag statistical outliers using the IQR fence method."""
    Q1, Q3 = df[col].quantile(0.25), df[col].quantile(0.75)
    IQR     = Q3 - Q1
    lower, upper = Q1 - 1.5 * IQR, Q3 + 1.5 * IQR
    df["is_outlier"] = ~df[col].between(lower, upper)
    n_out = df["is_outlier"].sum()
    log.info(f"Flagged {n_out} outlier rows in '{col}' (IQR fence: {lower:.0f}–{upper:.0f}).")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 8 — COLUMN NORMALISATION
# ═══════════════════════════════════════════════════════════════════════════════

def normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Standardise text columns: strip whitespace, title-case."""
    for col in ["product", "category", "region", "day_of_week"]:
        df[col] = df[col].str.strip().str.title()
    log.info("Normalised text columns.")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# PIPELINE ORCHESTRATOR
# ═══════════════════════════════════════════════════════════════════════════════

def run_cleaning_pipeline(raw_path: str, out_path: str) -> pd.DataFrame:
    """Execute the full cleaning pipeline end-to-end."""
    log.info("=" * 55)
    log.info("  RETAIL ANALYTICS — DATA CLEANING PIPELINE")
    log.info("=" * 55)

    df = load_raw(raw_path)
    df = drop_duplicates(df)
    df = handle_missing(df)
    df = fix_anomalies(df)
    df = parse_dates(df)
    df = engineer_features(df)
    df = compute_growth_rates(df)
    df = flag_outliers(df)
    df = normalise_columns(df)

    # Final sort
    df = df.sort_values("date").reset_index(drop=True)

    # Save
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path, index=False)
    log.info(f"✅  Clean dataset saved → {out_path}  ({len(df):,} rows)")
    log.info(f"    Columns: {list(df.columns)}")

    # Quick summary stats
    log.info("\n── Revenue Summary ──────────────────────────────")
    log.info(f"  Total Revenue : CAD ${df['revenue'].sum():>12,.0f}")
    log.info(f"  Total Profit  : CAD ${df['profit'].sum():>12,.0f}")
    log.info(f"  Avg Margin    :     {df['profit_margin'].mean():>10.1f}%")
    log.info(f"  Transactions  :     {len(df):>10,}")

    return df


if __name__ == "__main__":
    run_cleaning_pipeline(
        raw_path="../data/raw/sales_raw.csv",
        out_path="../data/processed/sales_clean.csv",
    )
