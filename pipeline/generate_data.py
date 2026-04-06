"""
generate_data.py
================
Generates a realistic synthetic retail sales dataset for Canada.
Simulates 3 years of e-commerce/retail transactions across 5 provinces.

Author: Portfolio Project — Data Engineering Demo
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import random
import os

# ─── Reproducibility ──────────────────────────────────────────────────────────
random.seed(42)
np.random.seed(42)

# ─── Configuration ────────────────────────────────────────────────────────────
START_DATE = datetime(2022, 1, 1)
END_DATE   = datetime(2024, 12, 31)
N_RECORDS  = 15_000

REGIONS = {
    "Ontario":          0.38,
    "British Columbia": 0.22,
    "Alberta":          0.18,
    "Quebec":           0.15,
    "Manitoba":         0.07,
}

CATEGORIES = {
    "Computing":   ["Laptop Pro 15", "Laptop Air 13", "Desktop PC", "Chromebook"],
    "Smartphones": ["iPhone 15 Pro", "Galaxy S24", "Pixel 8", "OnePlus 12"],
    "Audio":       ["AirPods Pro", "Sony WH-1000XM5", "Bose QC45", "JBL Flip 6"],
    "Wearables":   ["Apple Watch S9", "Galaxy Watch 6", "Fitbit Charge 6", "Garmin Venu"],
    "Accessories": ["USB-C Hub", "Mechanical Keyboard", "27in Monitor", "Webcam 4K"],
}

# Base price & cost margins per category
PRICE_RANGES = {
    "Computing":   (699,  2499, 0.52),   # (min, max, cost_ratio)
    "Smartphones": (599,  1399, 0.58),
    "Audio":       (49,    449, 0.42),
    "Wearables":   (149,   699, 0.48),
    "Accessories": (29,    599, 0.40),
}


def generate_date_series(n: int) -> list[datetime]:
    """
    Generate dates with realistic seasonal patterns:
    - Q4 (Oct–Dec) peaks for Black Friday & holidays
    - Q1 slight dip post-holidays
    - Slight summer uptick
    """
    total_days = (END_DATE - START_DATE).days
    all_dates  = [START_DATE + timedelta(days=i) for i in range(total_days)]

    # Weight by month (seasonal pattern)
    weights = []
    for d in all_dates:
        m = d.month
        if   m in (11, 12):  w = 3.2   # Black Friday / holiday peak
        elif m in (1, 2):    w = 0.7   # Post-holiday slump
        elif m in (6, 7, 8): w = 1.3   # Summer bump
        elif m in (9, 10):   w = 1.1   # Back-to-school
        else:                w = 1.0
        weights.append(w)

    total_w = sum(weights)
    probs   = [w / total_w for w in weights]
    chosen  = np.random.choice(all_dates, size=n, p=probs)
    return chosen.tolist()


def generate_discount(category: str, date: datetime) -> float:
    """
    Assign discounts based on seasonality and category.
    Black Friday (late Nov) and Boxing Day (Dec 26) get heavy discounts.
    """
    base = {"Computing": 0.05, "Smartphones": 0.03, "Audio": 0.08,
            "Wearables": 0.07, "Accessories": 0.10}[category]

    month, day = date.month, date.day
    if month == 11 and day >= 24:   base += 0.15   # Black Friday week
    if month == 12 and day == 26:   base += 0.20   # Boxing Day
    if month == 1  and day <= 7:    base += 0.10   # New Year clearance

    # Add random noise ±3%
    discount = round(min(base + np.random.uniform(-0.03, 0.03), 0.45), 2)
    return max(discount, 0.0)


def build_dataset() -> pd.DataFrame:
    """Main dataset constructor — returns raw DataFrame."""
    print("⚙️  Generating raw sales data …")

    region_names = list(REGIONS.keys())
    region_probs = list(REGIONS.values())
    cat_names    = list(CATEGORIES.keys())

    records = []
    dates   = generate_date_series(N_RECORDS)

    for i, date in enumerate(dates):
        txn_id   = f"TXN-{2022 + (date.year - 2022)}-{str(i+1).zfill(6)}"
        region   = np.random.choice(region_names, p=region_probs)
        category = np.random.choice(cat_names)
        product  = random.choice(CATEGORIES[category])

        p_min, p_max, cost_ratio = PRICE_RANGES[category]
        unit_price = round(random.uniform(p_min, p_max), 2)

        quantity   = int(np.random.choice([1, 1, 1, 2, 2, 3], p=[0.55, 0.2, 0.1, 0.08, 0.05, 0.02]))
        discount   = generate_discount(category, date)
        revenue    = round(unit_price * quantity * (1 - discount), 2)
        cost       = round(unit_price * quantity * cost_ratio, 2)

        # Inject ~3% missing values & anomalies (realistic dirty data)
        if np.random.rand() < 0.015: revenue = None
        if np.random.rand() < 0.010: region  = None
        if np.random.rand() < 0.005: quantity = -quantity   # data entry error

        records.append({
            "transaction_id": txn_id,
            "date":           date.strftime("%Y-%m-%d"),
            "product":        product,
            "category":       category,
            "region":         region,
            "quantity":       quantity,
            "unit_price":     unit_price,
            "discount_pct":   discount,
            "revenue":        revenue,
            "cost":           cost,
            "customer_id":    f"CUST-{random.randint(1000, 9999)}",
        })

    df = pd.DataFrame(records)
    print(f"✅  Generated {len(df):,} raw records.")
    return df


if __name__ == "__main__":
    os.makedirs("../data/raw", exist_ok=True)
    df = build_dataset()
    out_path = "../data/raw/sales_raw.csv"
    df.to_csv(out_path, index=False)
    print(f"💾  Saved → {out_path}")
    print(df.head(3).to_string())
