"""
Forecast journalier automatisé.

Reconstruit le dataset, réentraîne le modèle et génère les forecasts.
Conçu pour être planifié (cron / Task Scheduler).

Usage:
    python src/run_daily_forecast.py

Cron example (tous les jours à 3h):
    0 3 * * * cd /path/to/mvp_metro_ia_api && .venv/bin/python src/run_daily_forecast.py >> logs/daily.log 2>&1
"""
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LOG_DIR = ROOT / "logs"

STEPS = [
    ("Build dataset",        SRC / "build_dataset.py"),
    ("Train score model",    SRC / "train_score.py"),
    ("Forecast + risk index", SRC / "forecast.py"),
    ("Data quality checks",  SRC / "data_quality_checks.py"),
]


def run_step(name: str, script: Path) -> bool:
    print(f"  [{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {name}...", flush=True)
    t0 = time.time()
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(ROOT),
    )
    elapsed = time.time() - t0
    if result.returncode != 0:
        print(f"    FAILED (exit {result.returncode}) after {elapsed:.1f}s")
        return False
    print(f"    OK ({elapsed:.1f}s)")
    return True


def main() -> None:
    LOG_DIR.mkdir(exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n{'='*60}")
    print(f"  Daily Forecast — {ts}")
    print(f"{'='*60}")

    t_start = time.time()
    failed = []

    for name, script in STEPS:
        if not run_step(name, script):
            failed.append(name)
            break

    elapsed = time.time() - t_start
    print(f"\n{'='*60}")
    if failed:
        print(f"  FAILED at: {', '.join(failed)} ({elapsed:.1f}s)")
    else:
        print(f"  Daily forecast OK — {elapsed:.1f}s")
    print(f"{'='*60}\n")

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
