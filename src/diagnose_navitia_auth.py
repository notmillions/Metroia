import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from utils import PROCESSED_DIR, ROOT, env, load_env


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _detect_mode(base: str) -> str:
    base_l = (base or "").lower()
    if "prim.iledefrance-mobilites.fr/marketplace" in base_l:
        return "prim_marketplace"
    return "navitia_classic"


def _build_endpoint(base: str, coverage: str, mode: str) -> Tuple[str, Dict[str, str]]:
    base = (base or "").rstrip("/")
    coverage = coverage or "idfm"
    if mode == "prim_marketplace":
        return (
            f"{base}/lines",
            {"count": "1", "disable_disruption": "true"},
        )
    # Navitia classic
    if coverage:
        return (f"{base}/coverage/{coverage}/lines", {"count": "1"})
    return (f"{base}/coverage", {})


def _extract_error(resp: requests.Response) -> str:
    text = ""
    try:
        data = resp.json()
        if isinstance(data, dict):
            for key in ("message", "error", "error_description", "errors"):
                if key in data:
                    text = str(data[key])
                    break
            if not text:
                text = json.dumps(data, ensure_ascii=False)
        else:
            text = str(data)
    except Exception:
        text = resp.text
    text = " ".join(text.split())
    return text[:300]


def _attempt_request(
    url: str, params: Dict[str, str], headers: Dict[str, str]
) -> Tuple[Optional[int], Optional[str]]:
    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
        if resp.status_code == 200:
            return resp.status_code, None
        return resp.status_code, _extract_error(resp)
    except Exception as exc:
        msg = f"{type(exc).__name__}: {str(exc)}"
        return None, msg[:300]


def _format_attempts(attempts: List[Dict[str, Optional[str]]]) -> List[str]:
    lines = [
        "| auth_header | status | error |",
        "| --- | --- | --- |",
    ]
    for item in attempts:
        status = item.get("status") or ""
        err = (item.get("error") or "").replace("|", "\\|")
        lines.append(f"| {item.get('auth_header')} | {status} | {err} |")
    return lines


def _recommendations(
    token_present: bool, attempts: List[Dict[str, Optional[str]]], mode: str
) -> List[str]:
    recos: List[str] = []
    if not token_present:
        recos.append("- Token manquant: définir `PRIM_NAVITIA_TOKEN` ou `NAVITIA_TOKEN` dans `.env`.")
        return recos

    winner = next((a for a in attempts if a.get("status") == "200"), None)
    if winner:
        recos.append(f"- OK: header gagnant = `{winner.get('auth_header')}`.")
        return recos

    errors_text = " ".join([a.get("error", "") or "" for a in attempts]).lower()
    statuses = {a.get("status") for a in attempts if a.get("status")}

    if "no api key found" in errors_text:
        recos.append("- 401 'No API key found': header non reconnu. Tester `apiKey` (camelCase) en PRIM.")
    if "invalid token" in errors_text:
        recos.append("- 401 'invalid token': token invalide/expiré ou produit Navitia non activé.")
    if "403" in statuses or any(a.get("status") == "403" for a in attempts):
        recos.append(
            "- 403: vérifier l’accès produit et la connexion PRIM (Generic access v2 requiert connexion)."
        )
    if "429" in statuses or any(a.get("status") == "429" for a in attempts):
        recos.append("- 429: quota atteint (nouveaux tokens: quotas faibles). Réduire le débit.")
    if not recos:
        recos.append("- Aucun header ne marche: vérifier la base URL et l’activation produit.")

    if mode == "prim_marketplace":
        recos.append("- Mode PRIM: utiliser `.../marketplace/v2/navitia/lines` et non `.../coverage/idfm/lines`.")
    else:
        recos.append("- Mode Navitia classique: base attendue `https://api.navitia.io/v1`.")
    return recos


def main() -> int:
    load_env()
    token = env("PRIM_NAVITIA_TOKEN") or env("NAVITIA_TOKEN")
    base = env("NAVITIA_BASE", "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia")
    coverage = env("NAVITIA_COVERAGE", "idfm")
    cwd = Path.cwd().resolve()
    cwd_is_root = cwd == ROOT.resolve()
    token_present = token is not None and token != ""

    mode = _detect_mode(base)
    url, params = _build_endpoint(base, coverage, mode)

    attempts: List[Dict[str, Optional[str]]] = []
    headers_list = [
        ("apikey", {"apikey": token} if token_present else {}),
        ("apiKey", {"apiKey": token} if token_present else {}),
        ("Authorization", {"Authorization": token} if token_present else {}),
        ("Authorization Bearer", {"Authorization": f"Bearer {token}"} if token_present else {}),
    ]

    for label, headers in headers_list:
        if not token_present:
            attempts.append(
                {"auth_header": label, "status": "skipped", "error": "missing token"}
            )
            continue
        status, err = _attempt_request(url, params, headers)
        attempts.append(
            {"auth_header": label, "status": str(status) if status else "error", "error": err}
        )

    report_lines: List[str] = [
        "# Navitia Auth Diagnostics",
        "",
        f"- Timestamp (UTC): `{_utc_now()}`",
        f"- Project root: `{ROOT}`",
        f"- CWD: `{cwd}`",
        f"- CWD is project root: `{cwd_is_root}`",
        f"- Token present: `{token_present}`",
        f"- NAVITIA_BASE: `{base}`",
        f"- NAVITIA_COVERAGE: `{coverage}`",
        f"- Mode: `{mode}`",
        f"- Test URL: `{url}`",
        "",
        "## Attempts",
        *_format_attempts(attempts),
        "",
        "## Recommendations",
        *(_recommendations(token_present, attempts, mode) or ["- None."]),
    ]

    report_path = PROCESSED_DIR / "navitia_auth_report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

    print(f"[Navitia Auth] Report written: {report_path}")
    winner = next((a for a in attempts if a.get("status") == "200"), None)
    if winner:
        print(f"[Navitia Auth] OK: header={winner.get('auth_header')}")
        return 0
    print("[Navitia Auth] No successful header. See report for details.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
