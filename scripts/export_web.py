"""Construit la démo autonome depuis les tables locales, sans clé ni réseau."""
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"


def rows(name):
    with (DATA / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def export():
    monthly = defaultdict(Counter)
    labels = {}
    seen = set()
    for row in rows("line_timeseries"):
        key = row["line_id"]
        day = row["date"]
        if (key, day) in seen:
            raise ValueError(f"Doublon : {key} {day}")
        seen.add((key, day))
        labels[key] = row["line_name"]
        monthly[key][day[:7]] += float(row["y"])

    estimates = defaultdict(dict)
    for row in rows("forecasts"):
        key = row["line_id"]
        month = row["date"][:7]
        if month in estimates[key]:
            raise ValueError(f"Projection dupliquée : {key} {month}")
        estimates[key][month] = float(row["yhat"])

    risk = {row["line_id"]: float(row["risk_0_100"]) for row in rows("risk_index")}
    if set(monthly) != set(estimates) or set(monthly) != set(risk):
        raise ValueError("Les lignes des trois tables diffèrent.")

    records = []
    for key in sorted(monthly):
        history = sorted(monthly[key].items())
        forecast = sorted(estimates[key].items())
        if len(forecast) != 12 or history[-1][0] >= forecast[0][0]:
            raise ValueError(f"Horizon incohérent pour {key}")
        threshold = statistics.quantiles(list(monthly[key].values()), n=10, method="inclusive")[8]
        count = sum(value > threshold for value in estimates[key].values()) if threshold else 0
        if abs(count * 100 / 12 - risk[key]) > 0.001:
            raise ValueError(f"Indice incohérent pour {key}")
        records.append(dict(name=labels[key], id=key, obs=history,
                            fc=[(m, round(v)) for m, v in forecast], risk=round(risk[key], 1)))

    dest = ROOT / "public" / "lignes.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(records, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(seen)} observations, {len(records)} lignes, {sum(len(x['obs']) for x in records)} mois-lignes")


if __name__ == "__main__":
    export()
