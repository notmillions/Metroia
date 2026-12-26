"""
Build stop_area -> line mapping efficiently.

Strategy: instead of querying each stop_area -> lines (slow, 700+ API calls),
we query each rail LINE -> stop_areas (~60 API calls for all rail modes).
Then cross-reference with idfm_stop_area_mapping.csv for ID_REFA_LDA codes.
"""

import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pandas as pd
import requests

from utils import PROCESSED_DIR, RAW_DIR, env, load_env

RAIL_MODES = {
    "Métro", "Metro",
    "RER",
    "Train Transilien",
    "TER",
    "Tramway",
    "Orlyval, CDG VAL", "RailShuttle",
    "Funiculaire", "CableWay",
}


def _latest_navitia_dir() -> Optional[Path]:
    candidates = sorted([p for p in RAW_DIR.glob("navitia_*") if p.is_dir()])
    return candidates[-1] if candidates else None


def _navitia_base_path(base: str, coverage: str) -> str:
    base = base.rstrip("/")
    if "prim.iledefrance-mobilites.fr/marketplace" in base.lower():
        return base
    return f"{base}/coverage/{coverage}"


def _request_with_backoff(
    session: requests.Session, url: str, params: Dict[str, str], min_sleep: float = 0.0
) -> requests.Response:
    wait_s = max(min_sleep, 1.0)
    for _ in range(6):
        if min_sleep:
            time.sleep(min_sleep)
        resp = session.get(url, params=params, timeout=30)
        if resp.status_code == 429:
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    wait_s = max(wait_s, float(retry_after))
                except ValueError:
                    pass
            time.sleep(wait_s)
            wait_s = min(wait_s * 2, 60)
            continue
        return resp
    return resp


def _load_rail_lines(navitia_dir: Path) -> List[Dict]:
    lines_json = navitia_dir / "lines.json"
    if not lines_json.exists():
        raise FileNotFoundError(f"Missing {lines_json}")
    with lines_json.open("r", encoding="utf-8") as f:
        lines = json.load(f)
    rail = []
    for l in lines:
        mode = l.get("commercial_mode", {}).get("name", "")
        if mode in RAIL_MODES:
            rail.append(l)
    return rail


def _fetch_stop_areas_for_line(
    session: requests.Session, base_path: str, line_id: str, min_sleep: float
) -> List[Dict]:
    url = f"{base_path}/lines/{line_id}/stop_areas"
    all_stop_areas = []
    start_page = 0
    while True:
        params = {"count": "1000", "start_page": str(start_page)}
        resp = _request_with_backoff(session, url, params, min_sleep)
        if resp.status_code >= 400:
            break
        data = resp.json()
        chunk = data.get("stop_areas", [])
        if not chunk:
            break
        all_stop_areas.extend(chunk)
        pagination = data.get("pagination", {})
        total = pagination.get("total_result", 0)
        if len(all_stop_areas) >= total:
            break
        start_page += 1
    return all_stop_areas


def _extract_multimodal_id(stop_area: Dict) -> Optional[str]:
    src_re = re.compile(r"multimodalStopPlace:(\d+)")
    for code in stop_area.get("codes", []):
        val = str(code.get("value", "")).strip()
        m = src_re.search(val)
        if m:
            return m.group(1)
    sa_id = stop_area.get("id", "")
    m = re.search(r"stop_area:IDFM:(\d+)", sa_id)
    if m:
        return m.group(1)
    return None


def main() -> int:
    load_env()
    token = os.environ.get("NAVITIA_TOKEN") or os.environ.get("PRIM_NAVITIA_TOKEN")
    if not token:
        print("[StopArea->Line] NAVITIA_TOKEN / PRIM_NAVITIA_TOKEN missing")
        return 1

    base = env("NAVITIA_BASE", "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia")
    coverage = env("NAVITIA_COVERAGE", "idfm")
    min_sleep = float(env("NAVITIA_SLEEP", "0") or 0.0)

    navitia_dir = _latest_navitia_dir()
    if not navitia_dir:
        print("[StopArea->Line] No navitia_* directory found")
        return 1

    rail_lines = _load_rail_lines(navitia_dir)
    print(f"[StopArea->Line] Found {len(rail_lines)} rail lines to query")

    session = requests.Session()
    session.headers.update({"apiKey": token})
    base_path = _navitia_base_path(base, coverage)

    # Build mapping: stop_area_id -> [(line_id, line_name)]
    stop_area_to_lines: Dict[str, Set[Tuple[str, str]]] = defaultdict(set)
    # Also collect stop_area metadata
    stop_area_meta: Dict[str, Dict] = {}

    for idx, line in enumerate(rail_lines, start=1):
        line_id = line["id"]
        line_name = line.get("name", "")
        mode = line.get("commercial_mode", {}).get("name", "")
        print(f"[StopArea->Line] ({idx}/{len(rail_lines)}) {line_id} | {line_name} ({mode})")

        stop_areas = _fetch_stop_areas_for_line(session, base_path, line_id, min_sleep)
        for sa in stop_areas:
            sa_id = sa.get("id", "")
            if not sa_id:
                continue
            stop_area_to_lines[sa_id].add((line_id, line_name))
            if sa_id not in stop_area_meta:
                stop_area_meta[sa_id] = sa

    print(f"[StopArea->Line] Mapped {len(stop_area_to_lines)} stop_areas to lines")

    # Build stop_area_lines.csv
    stop_area_lines_rows = []
    for sa_id, line_set in sorted(stop_area_to_lines.items()):
        for lid, lname in sorted(line_set):
            stop_area_lines_rows.append((sa_id, lid, lname))

    df_sa_lines = pd.DataFrame(
        stop_area_lines_rows,
        columns=["stop_area_id", "navitia_line_id", "navitia_line_name"],
    )
    sa_lines_path = PROCESSED_DIR / "stop_area_lines.csv"
    df_sa_lines.to_csv(sa_lines_path, index=False)
    print(f"[StopArea->Line] Wrote {sa_lines_path} ({len(df_sa_lines)} rows)")

    # Load existing idfm_stop_area_mapping.csv to cross-reference with ID_REFA_LDA
    mapping_path = PROCESSED_DIR / "idfm_stop_area_mapping.csv"
    if mapping_path.exists():
        df_mapping = pd.read_csv(mapping_path, dtype=str).fillna("")
    else:
        # Build from stop_area metadata
        rows = []
        for sa_id, sa in stop_area_meta.items():
            mm_id = _extract_multimodal_id(sa)
            if mm_id:
                rows.append(("ID_REFA_LDA", mm_id, sa_id, "source_multimodalStopPlace"))
        df_mapping = pd.DataFrame(rows, columns=["code_type", "code_value", "stop_area_id", "match_source"])
        df_mapping.to_csv(mapping_path, index=False)
        print(f"[StopArea->Line] Created {mapping_path} ({len(df_mapping)} rows)")

    # Build idfm_stop_line_mapping.csv by joining mapping + stop_area_lines
    df_mapping_valid = df_mapping[df_mapping["stop_area_id"].str.strip() != ""].copy()
    df_stop_line = df_mapping_valid.merge(df_sa_lines, on="stop_area_id", how="inner")
    stop_line_path = PROCESSED_DIR / "idfm_stop_line_mapping.csv"
    df_stop_line.to_csv(stop_line_path, index=False)
    print(f"[StopArea->Line] Wrote {stop_line_path} ({len(df_stop_line)} rows)")

    # Report
    report_path = PROCESSED_DIR / "stop_area_line_mapping_report.md"
    unmapped_stations = set(df_mapping_valid["stop_area_id"]) - set(stop_area_to_lines.keys())
    unique_lines = df_sa_lines["navitia_line_id"].nunique() if not df_sa_lines.empty else 0
    report = [
        "# Stop Area -> Line Mapping Report",
        "",
        f"- Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- Strategy: line -> stop_areas (reversed, fast)",
        f"- Rail lines queried: {len(rail_lines)}",
        f"- Stop areas with lines: {len(stop_area_to_lines)}",
        f"- Unique lines found: {unique_lines}",
        f"- stop_area_lines.csv rows: {len(df_sa_lines)}",
        f"- idfm_stop_line_mapping.csv rows: {len(df_stop_line)}",
        f"- Stations without line mapping: {len(unmapped_stations)}",
    ]
    report_path.write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"[StopArea->Line] Wrote {report_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
