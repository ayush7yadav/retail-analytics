"""
run_pipeline.py
===============
Orchestrates the full ETL pipeline with error handling, retries, and logging.

Usage:
    python run_pipeline.py               # Run full pipeline
    python run_pipeline.py --step clean  # Run only cleaning step
    python run_pipeline.py --schedule    # Run on daily schedule (8 AM)

Author: Portfolio Project — Data Engineering Demo
"""

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

# ─── Configure root logger ────────────────────────────────────────────────────
LOG_DIR = Path("../logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)

log_file = LOG_DIR / f"pipeline_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_file),
    ],
)
log = logging.getLogger("pipeline")


# ─── Step runners with retry ──────────────────────────────────────────────────

def run_with_retry(fn, step_name: str, max_retries: int = 3, delay: float = 5.0):
    """Wrap a pipeline step with retry logic and timing."""
    for attempt in range(1, max_retries + 1):
        try:
            log.info(f"▶ Starting step: {step_name}  (attempt {attempt}/{max_retries})")
            t0 = time.perf_counter()
            fn()
            elapsed = time.perf_counter() - t0
            log.info(f"✅  {step_name} completed in {elapsed:.1f}s")
            return True
        except Exception as exc:
            log.error(f"❌  {step_name} failed: {exc}")
            if attempt < max_retries:
                log.info(f"   Retrying in {delay}s …")
                time.sleep(delay)
            else:
                log.critical(f"   {step_name} exhausted all retries. Aborting pipeline.")
                return False
    return False


def step_generate():
    from generate_data import build_dataset
    from pathlib import Path
    import os
    os.makedirs("../data/raw", exist_ok=True)
    df = build_dataset()
    df.to_csv("../data/raw/sales_raw.csv", index=False)


def step_clean():
    from clean_data import run_cleaning_pipeline
    run_cleaning_pipeline(
        raw_path="../data/raw/sales_raw.csv",
        out_path="../data/processed/sales_clean.csv",
    )


def step_load():
    from load_to_db import run_load_pipeline
    run_load_pipeline()


# ─── Full pipeline ─────────────────────────────────────────────────────────────

STEPS = {
    "generate": step_generate,
    "clean":    step_clean,
    "load":     step_load,
}


def run_pipeline(steps: list[str] = None):
    """Run the full or partial ETL pipeline."""
    steps = steps or list(STEPS.keys())

    log.info("=" * 60)
    log.info("  RETAIL ANALYTICS — ETL PIPELINE")
    log.info(f"  Started : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    log.info(f"  Steps   : {' → '.join(steps)}")
    log.info("=" * 60)

    t_total = time.perf_counter()
    failed  = []

    for step_name in steps:
        fn = STEPS.get(step_name)
        if not fn:
            log.warning(f"Unknown step '{step_name}' — skipping.")
            continue
        ok = run_with_retry(fn, step_name)
        if not ok:
            failed.append(step_name)
            break     # Stop pipeline on failure

    total_s = time.perf_counter() - t_total
    log.info("=" * 60)
    if failed:
        log.error(f"Pipeline FAILED at step: {failed[0]}  (total {total_s:.1f}s)")
        sys.exit(1)
    else:
        log.info(f"Pipeline COMPLETE — all steps passed in {total_s:.1f}s")
        log.info(f"Log saved → {log_file}")


# ─── Scheduler (simple cron-style) ───────────────────────────────────────────

def run_scheduled(hour: int = 8, minute: int = 0):
    """Run the pipeline every day at the specified time (UTC)."""
    import schedule
    log.info(f"Scheduler active — pipeline runs daily at {hour:02d}:{minute:02d} UTC")
    schedule.every().day.at(f"{hour:02d}:{minute:02d}").do(run_pipeline)
    while True:
        schedule.run_pending()
        time.sleep(30)


# ─── CLI ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Retail Analytics ETL Pipeline")
    parser.add_argument(
        "--step", choices=list(STEPS.keys()),
        help="Run only a specific pipeline step"
    )
    parser.add_argument(
        "--schedule", action="store_true",
        help="Run pipeline on a daily schedule"
    )
    args = parser.parse_args()

    if args.schedule:
        run_scheduled()
    elif args.step:
        run_pipeline([args.step])
    else:
        run_pipeline()
