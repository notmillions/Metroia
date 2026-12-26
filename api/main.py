"""Metro IA — API de prédiction (FastAPI)."""
from fastapi import FastAPI

from .routes_forecast import router
from .services_forecast import reload

app = FastAPI(
    title="Metro IA API",
    description="API de prédiction d'affluence des lignes de transport d'Île-de-France",
    version="1.0.0",
)

app.include_router(router)


@app.post("/reload")
def reload_data():
    """Recharge les données depuis data/processed/."""
    reload()
    return {"status": "ok"}


@app.get("/health")
def health():
    return {"status": "ok"}
