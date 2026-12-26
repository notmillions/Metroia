"""Routes forecast — endpoints for line listing and forecast queries."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from .services_forecast import get_forecast, list_lines

router = APIRouter()


@router.get("/lines")
def get_lines():
    """Liste des lignes disponibles avec métadonnées."""
    try:
        return list_lines()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.get("/forecast/{line_id:path}")
def get_line_forecast(line_id: str, date: Optional[str] = Query(None)):
    """Forecast pour une ligne. Optionnel : ?date=YYYY-MM-DD."""
    try:
        result = get_forecast(line_id, date)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result
