from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

import requests

from utils import PROCESSED_DIR, env, load_env


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _attempt(url: str, token: Optional[str]) -> Tuple[Optional[int], Optional[str]]:
    headers = {"apikey": token} if token else {}
    try:
        resp = requests.get(url, headers=headers, params={"limit": 1}, timeout=20)
        if resp.status_code == 200:
            return resp.status_code, None
        msg = " ".join(resp.text.split())
        return resp.status_code, msg[:300]
    except Exception as exc:
        msg = f"{type(exc).__name__}: {str(exc)}"
        return None, msg[:300]


def main() -> int:
    load_env()
    token = env("IDFM_API_KEY")
    base = env("IDFM_ODATA_BASE", "https://data.iledefrance-mobilites.fr")
    url = f"{base.rstrip('/')}/api/explore/v2.1/catalog/datasets"

    token_present = token is not None and token != ""
    status, err = _attempt(url, token if token_present else None)

    report_lines = [
        "# IDFM OpenData Auth Diagnostics",
        "",
        f"- Timestamp (UTC): `{_utc_now()}`",
        f"- Base URL: `{base}`",
        f"- Token present: `{token_present}`",
        f"- Test URL: `{url}`",
        "",
        "## Result",
        f"- Status: `{status if status is not None else 'error'}`",
        f"- Error: `{err or ''}`",
        "",
        "## Recommendations",
    ]

    if not token_present:
        report_lines.append("- Token manquant: définir `IDFM_API_KEY` si nécessaire.")
    elif status == 200:
        report_lines.append("- OK: accès OpenData fonctionnel.")
    elif status in (401, 403):
        report_lines.append("- 401/403: vérifier la clé OpenData et les droits.")
    else:
        report_lines.append("- Vérifier l’endpoint et la connectivité réseau.")

    report_path = PROCESSED_DIR / "idfm_opendata_auth_report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

    print(f"[IDFM OpenData Auth] Report written: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
