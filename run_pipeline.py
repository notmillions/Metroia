"""
Orchestrateur complet du pipeline Metro IA.

Usage:
    python run_pipeline.py              # pipeline complet
    python run_pipeline.py --skip-ingest  # sans re-ingestion
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"

STEPS = [
    ("Ingest Navitia",              SRC / "ingest_navitia.py"),
    ("Ingest IDFM",                 SRC / "ingest_idfm.py"),
    ("Build stop_area→line mapping", SRC / "build_stop_area_line_mapping.py"),
    ("Build dataset",               SRC / "build_dataset.py"),
    ("Train score model",           SRC / "train_score.py"),
    ("Forecast + risk index",       SRC / "forecast.py"),
]

INGEST_STEPS = {"Ingest Navitia", "Ingest IDFM", "Build stop_area→line mapping"}


def run_step(name: str, script: Path) -> bool:
    print(f"\n{'='*60}")
    print(f"  {name}")
    print(f"  {script.name}")
    print(f"{'='*60}")
    t0 = time.time()
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(ROOT),
    )
    elapsed = time.time() - t0
    if result.returncode != 0:
        print(f"  FAILED (exit {result.returncode}) after {elapsed:.1f}s")
        return False
    print(f"  OK ({elapsed:.1f}s)")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Metro IA pipeline")
    parser.add_argument("--skip-ingest", action="store_true",
                        help="Skip ingestion steps (Navitia, IDFM, mapping API)")
    args = parser.parse_args()

    print("Metro IA — Pipeline complet")
    print(f"Root: {ROOT}")
    t_start = time.time()
    failed = []

    for name, script in STEPS:
        if args.skip_ingest and name in INGEST_STEPS:
            print(f"\n  SKIP: {name}")
            continue
        ok = run_step(name, script)
        if not ok:
            failed.append(name)
            print(f"\n  Pipeline stopped at: {name}")
            break

    elapsed = time.time() - t_start
    print(f"\n{'='*60}")
    if failed:
        print(f"  Pipeline FAILED at: {', '.join(failed)}")
    else:
        print(f"  Pipeline OK — {elapsed:.1f}s total")
    print(f"{'='*60}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
