"""Public-works anomaly detector (Baladiya-Trust, Track 4) — Person B.

Input: one row per inspection (from Amen's `Inspection` model, plus the paid % computed
from `Tranche.settled_amount_tnd / WorkProject.contract_value_tnd`):

    project_id, inspection_id, milestone_id (optional), captured_at,
    progress_pct, paid_pct, distance_to_worksite_m, worksite_radius_m, gps_accuracy_m

Three layers, from the simplest to the most "intelligent":
  1. RULES (deterministic, explainable):
       - lag = paid % - progress %  > 20  -> PROGRESS_LAG_CRITICAL  (professor's threshold)
                                     > 10  -> PROGRESS_LAG_MEDIUM
       - inspection outside the worksite radius -> OUTSIDE_WORKSITE
       - reported progress going down a lot     -> PROGRESS_REGRESSION
  2. ROLLING Z-SCORE per project: is this week's progress jump far above the project's
     own recent rhythm?  z > 4 -> SUDDEN_PROGRESS_JUMP
  3. ISOLATION FOREST on 4 features: catches unusual COMBINATIONS no single rule sees.

Output: a list of dicts in the exact shape of Amen's `AnomalyEvent` model.
"""
import uuid
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from . import config as C

DETECTOR_NAME = "WorksProgressAnomalyDetector"
IF_FEATURES = ["lag_pp", "velocity_pp_per_day", "distance_ratio", "gps_accuracy_m"]

# priority when several reasons fire on the same inspection (first = most important)
PRIORITY = [
    ("rule_lag_critical", "PROGRESS_LAG_CRITICAL", "CRITICAL"),
    ("rule_outside_worksite", "OUTSIDE_WORKSITE", "HIGH"),
    ("zscore_jump", "SUDDEN_PROGRESS_JUMP", "HIGH"),
    ("rule_regression", "PROGRESS_REGRESSION", "MEDIUM"),
    ("rule_lag_medium", "PROGRESS_LAG_MEDIUM", "MEDIUM"),
    ("iforest_outlier", "ML_OUTLIER", "LOW"),
]


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["captured_at"] = pd.to_datetime(d["captured_at"], utc=True)
    d = d.sort_values(["project_id", "captured_at"]).reset_index(drop=True)
    g = d.groupby("project_id", sort=False)

    d["lag_pp"] = d["paid_pct"] - d["progress_pct"]
    d["progress_delta_pp"] = g["progress_pct"].diff().fillna(0.0)
    days = g["captured_at"].diff().dt.total_seconds().div(86400).fillna(7.0).clip(lower=0.5)
    d["velocity_pp_per_day"] = d["progress_delta_pp"] / days
    d["distance_ratio"] = d["distance_to_worksite_m"] / d["worksite_radius_m"].clip(lower=1)
    d["gps_accuracy_m"] = d["gps_accuracy_m"].fillna(d["gps_accuracy_m"].median())

    # rolling z-score: compare this delta with the PREVIOUS deltas of the same project only
    # (shift(1) = no peeking at the current value)
    past = g["progress_delta_pp"].shift(1)
    roll_mean = past.groupby(d["project_id"]).transform(
        lambda s: s.rolling(C.Z_WINDOW, min_periods=C.Z_MIN_PERIODS).mean())
    roll_std = past.groupby(d["project_id"]).transform(
        lambda s: s.rolling(C.Z_WINDOW, min_periods=C.Z_MIN_PERIODS).std())
    d["zscore"] = ((d["progress_delta_pp"] - roll_mean) / roll_std.clip(lower=C.Z_STD_FLOOR)).fillna(0.0)
    return d


class WorksAnomalyDetector:
    def __init__(self, contamination: float = C.IF_CONTAMINATION):
        self.contamination = contamination
        self.model = IsolationForest(n_estimators=200, contamination=contamination,
                                     random_state=C.IF_RANDOM_STATE)

    def score(self, df: pd.DataFrame, fit_on: pd.DataFrame | None = None) -> pd.DataFrame:
        """Return the input rows + features + one boolean column per detector + is_anomaly.

        fit_on: optional OTHER inspections to learn "normal" from (held-out evaluation). By default
        IsolationForest is fitted on `df` itself (unsupervised, as in production).
        """
        d = build_features(df)
        d["rule_lag_critical"] = d["lag_pp"] > C.LAG_CRITICAL_PP
        d["rule_lag_medium"] = (d["lag_pp"] > C.LAG_MEDIUM_PP) & ~d["rule_lag_critical"]
        d["rule_outside_worksite"] = d["distance_ratio"] > 1.0
        d["rule_regression"] = d["progress_delta_pp"] < -C.REGRESSION_PP
        d["zscore_jump"] = d["zscore"] > C.Z_THRESHOLD  # one-sided: only sudden INCREASES

        X = d[IF_FEATURES].to_numpy()
        X_fit = X if fit_on is None else build_features(fit_on)[IF_FEATURES].to_numpy()
        if len(X_fit) >= 20:  # IsolationForest needs a minimum of data to learn "normal"
            self.model.fit(X_fit)
            d["iforest_score"] = -self.model.decision_function(X)  # higher = more anomalous
            d["iforest_outlier"] = self.model.predict(X) == -1
        else:
            d["iforest_score"] = 0.0
            d["iforest_outlier"] = False

        d["rules_any"] = d[["rule_lag_critical", "rule_lag_medium", "rule_outside_worksite",
                            "rule_regression"]].any(axis=1)
        d["is_anomaly"] = d["rules_any"] | d["zscore_jump"] | d["iforest_outlier"]
        return d

    def detect(self, df: pd.DataFrame) -> list[dict]:
        """Return one AnomalyEvent-shaped dict per anomalous inspection."""
        d = self.score(df)
        now = datetime.now(timezone.utc).isoformat()
        events = []
        for _, r in d[d["is_anomaly"]].iterrows():
            fired = [col for col, _, _ in PRIORITY if bool(r[col])]
            _, anomaly_type, severity = next(p for p in PRIORITY if p[0] == fired[0])
            events.append({
                "event_id": str(uuid.uuid4()),
                "project_id": r["project_id"],
                "inspection_id": r.get("inspection_id"),
                "milestone_id": r.get("milestone_id"),
                "funding_round_id": None,
                "detector_name": DETECTOR_NAME,
                "detector_version": C.DETECTOR_VERSION,
                "anomaly_type": anomaly_type,
                "severity": severity,
                "score": round(float(r["iforest_score"]), 6),
                "features_summary": {  # numbers only, no personal data
                    "progress_pct": float(r["progress_pct"]),
                    "paid_pct": float(r["paid_pct"]),
                    "lag_pp": round(float(r["lag_pp"]), 2),
                    "progress_delta_pp": round(float(r["progress_delta_pp"]), 2),
                    "zscore": round(float(r["zscore"]), 2),
                    "distance_ratio": round(float(r["distance_ratio"]), 2),
                    "gps_accuracy_m": round(float(r["gps_accuracy_m"]), 1),
                    "detectors_fired": fired,
                },
                "explanation": explain(r, anomaly_type),
                "detected_at": now,
                "review_status": "OPEN",
            })
        return events


def explain(r, anomaly_type: str) -> str:
    if anomaly_type == "PROGRESS_LAG_CRITICAL":
        return (f"{r['paid_pct']:.0f}% of the contract is paid but only {r['progress_pct']:.0f}% of the works "
                f"is done (gap {r['lag_pp']:.0f} points > {C.LAG_CRITICAL_PP:.0f}). Freeze the next tranche.")
    if anomaly_type == "OUTSIDE_WORKSITE":
        return (f"Inspection taken {r['distance_ratio']:.1f}x the allowed radius away from the worksite: "
                f"the evidence may not come from this project.")
    if anomaly_type == "SUDDEN_PROGRESS_JUMP":
        return (f"Progress changed by {r['progress_delta_pp']:.0f} points in one inspection "
                f"(z-score {r['zscore']:.1f}), far from this project's usual rhythm.")
    if anomaly_type == "PROGRESS_REGRESSION":
        return f"Reported progress went DOWN by {-r['progress_delta_pp']:.0f} points since the previous inspection."
    if anomaly_type == "PROGRESS_LAG_MEDIUM":
        return f"Payments are {r['lag_pp']:.0f} points ahead of the works: watch the next inspection."
    return "Unusual combination of payment, progress, location and GPS accuracy (IsolationForest)."
