"""Sybil / duplicate vote-pattern detector (Baladiya-Trust, Track 4) — Person B.

Input: one row per contribution (Amen's `Contribution` model + the voter's account
creation date `User.date_joined`):

    contribution_id, funding_round_id, proposal_id, participant_id,
    amount_tnd, created_at, account_created_at

Idea: a "sybil ring" is one person controlling many fake accounts. Typical signs:
many votes to the SAME proposal in a few minutes, from VERY NEW accounts, with the
SAME amount. A legitimate community meeting can also create a burst, but from old accounts.

  1. RULE: burst >= 8 votes in 10 minutes AND >= 70 % new accounts (< 2 days) -> SYBIL_BURST
  2. ISOLATION FOREST on 4 features catches rings that are slower or more careful.
"""
import uuid
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from . import config as C

DETECTOR_NAME = "SybilVotePatternDetector"
IF_FEATURES = ["log_account_age_days", "burst_size", "new_account_share", "same_amount_share"]


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["created_at"] = pd.to_datetime(d["created_at"], utc=True)
    d["account_created_at"] = pd.to_datetime(d["account_created_at"], utc=True)
    d["account_age_days"] = ((d["created_at"] - d["account_created_at"]).dt.total_seconds() / 86400).clip(lower=0)
    d["log_account_age_days"] = np.log1p(d["account_age_days"])
    d["is_new_account"] = d["account_age_days"] < C.NEW_ACCOUNT_DAYS

    half_seconds = C.SYBIL_WINDOW_MINUTES * 60 / 2
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    d["burst_size"] = 0
    d["new_account_share"] = 0.0
    d["same_amount_share"] = 0.0
    for _, idx in d.groupby(["funding_round_id", "proposal_id"]).groups.items():
        sub = d.loc[idx].sort_values("created_at")
        t = (sub["created_at"] - epoch).dt.total_seconds().to_numpy()  # seconds since 1970
        lo = np.searchsorted(t, t - half_seconds, side="left")
        hi = np.searchsorted(t, t + half_seconds, side="right")
        new = sub["is_new_account"].to_numpy()
        amt = sub["amount_tnd"].to_numpy()
        for k, row_index in enumerate(sub.index):
            window_new, window_amt = new[lo[k]:hi[k]], amt[lo[k]:hi[k]]
            d.at[row_index, "burst_size"] = hi[k] - lo[k]
            d.at[row_index, "new_account_share"] = window_new.mean()
            d.at[row_index, "same_amount_share"] = (window_amt == amt[k]).mean()
    return d


class SybilVoteDetector:
    def __init__(self, contamination: float = C.VOTE_IF_CONTAMINATION):
        self.model = IsolationForest(n_estimators=200, contamination=contamination,
                                     random_state=C.IF_RANDOM_STATE)

    def score(self, df: pd.DataFrame, fit_on: pd.DataFrame | None = None) -> pd.DataFrame:
        """fit_on: optional OTHER contributions to learn "normal" from (held-out evaluation)."""
        d = build_features(df)
        d["rule_sybil_burst"] = (d["is_new_account"] & (d["burst_size"] >= C.SYBIL_MIN_BURST)
                                 & (d["new_account_share"] >= C.NEW_ACCOUNT_SHARE))
        X = d[IF_FEATURES].to_numpy()
        X_fit = X if fit_on is None else build_features(fit_on)[IF_FEATURES].to_numpy()
        if len(X_fit) >= 50:
            self.model.fit(X_fit)
            d["iforest_score"] = -self.model.decision_function(X)
            # IsolationForest alone may flag old, honest voters; only keep its alarms on NEW accounts
            d["iforest_outlier"] = (self.model.predict(X) == -1) & d["is_new_account"]
        else:
            d["iforest_score"] = 0.0
            d["iforest_outlier"] = False
        d["is_anomaly"] = d["rule_sybil_burst"] | d["iforest_outlier"]
        return d

    def detect(self, df: pd.DataFrame) -> list[dict]:
        d = self.score(df)
        now = datetime.now(timezone.utc).isoformat()
        events = []
        for _, r in d[d["is_anomaly"]].iterrows():
            is_burst = bool(r["rule_sybil_burst"])
            identical = r["same_amount_share"] >= C.SAME_AMOUNT_SHARE
            events.append({
                "event_id": str(uuid.uuid4()),
                "project_id": None,  # votes happen BEFORE a WorkProject exists
                "funding_round_id": r["funding_round_id"],
                "inspection_id": None,
                "milestone_id": None,
                "detector_name": DETECTOR_NAME,
                "detector_version": C.DETECTOR_VERSION,
                "anomaly_type": "SYBIL_BURST" if is_burst else "SUSPICIOUS_NEW_ACCOUNT_VOTE",
                "severity": "HIGH" if is_burst and identical else ("MEDIUM" if is_burst else "LOW"),
                "score": round(float(r["iforest_score"]), 6),
                "features_summary": {  # no participant id here: anomaly records stay non-personal
                    "proposal_id": str(r["proposal_id"]),
                    "contribution_id": str(r["contribution_id"]),
                    "account_age_days": round(float(r["account_age_days"]), 2),
                    "burst_size": int(r["burst_size"]),
                    "new_account_share": round(float(r["new_account_share"]), 2),
                    "same_amount_share": round(float(r["same_amount_share"]), 2),
                },
                "explanation": (
                    f"{int(r['burst_size'])} votes for the same proposal within {C.SYBIL_WINDOW_MINUTES} minutes, "
                    f"{r['new_account_share']:.0%} from accounts younger than {C.NEW_ACCOUNT_DAYS:g} days"
                    + (", almost all with the same amount." if identical else ".")
                    if is_burst else
                    f"Vote from a {r['account_age_days']:.1f}-day-old account with an unusual pattern "
                    f"(IsolationForest). Check the residency proof."
                ),
                "detected_at": now,
                "review_status": "OPEN",
            })
        return events
