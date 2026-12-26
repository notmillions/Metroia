import json
from pathlib import Path
from typing import List, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split


PROCESSED_DIR = Path("data/processed")
MODELS_DIR = Path("models")


def _safe_numeric(df: pd.DataFrame, cols: List[str]) -> pd.DataFrame:
    out = df[cols].copy()
    out = out.replace([np.inf, -np.inf], np.nan)
    for c in out.columns:
        if out[c].isna().any():
            med = out[c].median()
            fill = 0 if pd.isna(med) else med
            out[c] = out[c].fillna(fill)
    return out


def _growth_adjust(growth: pd.Series) -> pd.Series:
    g = growth.copy()
    g = g.replace([np.inf, -np.inf], np.nan).fillna(0)
    # Heuristic: if values look like percent (e.g., 20, 100), scale down.
    if g.abs().median() > 3 or g.abs().max() > 10:
        return g / 100.0
    return g


def _compute_proxy_target(df: pd.DataFrame) -> pd.Series:
    mean = df.get("mean", pd.Series(0, index=df.index)).replace([np.inf, -np.inf], np.nan).fillna(0)
    vol = df.get("volatility", pd.Series(0, index=df.index)).replace([np.inf, -np.inf], np.nan).fillna(0)
    growth = df.get("growth_rate", pd.Series(0, index=df.index))
    growth = _growth_adjust(growth)

    density = pd.Series(0, index=df.index, dtype="float64")
    if "nb_stop_points" in df.columns:
        nb_points = df["nb_stop_points"].replace([np.inf, -np.inf], np.nan).fillna(0)
        if "nb_stop_areas" in df.columns:
            nb_areas = df["nb_stop_areas"].replace([np.inf, -np.inf], np.nan).fillna(0)
            denom = nb_areas.replace(0, np.nan)
            density = (nb_points / denom).replace([np.inf, -np.inf], np.nan).fillna(0)
        else:
            density = nb_points

    return mean + growth - vol + density


def _build_reason_rows(line_ids: pd.Series, X: pd.DataFrame, importances: pd.Series) -> pd.DataFrame:
    # Rank per row by |zscore(feature)| * global_importance
    z = (X - X.mean()) / X.std(ddof=0).replace(0, 1)
    weights = importances.reindex(X.columns).fillna(0)
    scores = z.abs().mul(weights, axis=1)
    top1 = scores.idxmax(axis=1)
    scores2 = scores.copy()
    for idx, col in top1.items():
        scores2.at[idx, col] = -1
    top2 = scores2.idxmax(axis=1)
    reason = top1 + ", " + top2
    return pd.DataFrame({"line_id": line_ids, "reason": reason})


def main() -> None:
    features_path = PROCESSED_DIR / "line_features.csv"
    if not features_path.exists():
        raise FileNotFoundError(f"Missing: {features_path}")

    df = pd.read_csv(features_path)
    if "line_id" not in df.columns:
        raise RuntimeError("line_features.csv missing line_id")

    y = _compute_proxy_target(df)
    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    if not numeric_cols:
        raise RuntimeError("No numeric features available")

    X = _safe_numeric(df, numeric_cols)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    model = GradientBoostingRegressor(random_state=42)
    model.fit(X_train, y_train)
    preds = model.predict(X_test)
    mae = mean_absolute_error(y_test, preds)
    r2 = r2_score(y_test, preds)
    print(f"[Score] MAE={mae:.4f} R2={r2:.4f}")

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, MODELS_DIR / "score_model.pkl")

    score_raw = model.predict(X)
    s_min, s_max = float(np.min(score_raw)), float(np.max(score_raw))
    if s_max == s_min:
        score_0_100 = np.full_like(score_raw, 50.0, dtype="float64")
    else:
        score_0_100 = (score_raw - s_min) / (s_max - s_min) * 100.0

    scores_out = pd.DataFrame(
        {
            "line_id": df["line_id"].astype(str),
            "score_raw": score_raw,
            "automation_score_0_100": score_0_100,
        }
    )
    scores_out.to_csv(PROCESSED_DIR / "automation_scores.csv", index=False)

    importances = pd.Series(model.feature_importances_, index=X.columns).sort_values(ascending=False)
    importances.to_csv(PROCESSED_DIR / "feature_importance.csv", header=["importance"])

    explanations = _build_reason_rows(df["line_id"].astype(str), X, importances)
    explanations.to_csv(PROCESSED_DIR / "score_explanations.csv", index=False)

    metadata = {
        "mae": float(mae),
        "r2": float(r2),
        "nb_rows": int(len(df)),
        "nb_features": int(X.shape[1]),
    }
    (PROCESSED_DIR / "score_training_meta.json").write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
