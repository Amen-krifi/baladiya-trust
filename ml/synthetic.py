"""Synthetic Tunisian public-works and voting data WITH known anomalies (labels).

Real municipal data with confirmed fraud labels does not exist for the project, so we
simulate it: we decide which rows are anomalous ("ground truth"), then measure whether
the detectors find them -> Precision / Recall / F1.

A fixed `seed` makes every run identical (reproducible results for the report).
"""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

RADIUS_M = 500
START = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)


def _paid_pct(progress_prev: float) -> float:
    """Tranche schedule: 10 % advance, then 22.5 % each time a milestone (25/50/75/100 %) WAS reached."""
    return 10.0 + 22.5 * sum(progress_prev >= m for m in (25, 50, 75, 100))


def make_works_dataset(n_projects: int = 80, anomaly_project_share: float = 0.35, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for p in range(n_projects):
        n_weeks = int(rng.integers(12, 17))
        scenario = "NORMAL"
        if rng.random() < anomaly_project_share:
            scenario = rng.choice(["STALL_PAID", "GHOST_INSPECTION", "FAKE_JUMP", "REGRESSION"])
        k = int(rng.integers(3, n_weeks - 4))  # week where the anomaly starts

        progress, extra_paid, schedule_at_extra = 0.0, 0.0, None
        for w in range(n_weeks):
            label, kind = 0, ""
            prev = progress
            inc = float(np.clip(rng.normal(7.5, 2.5), 0, 20))
            if scenario == "STALL_PAID" and k <= w < k + 3:
                inc = 0.0                      # works frozen for 3 weeks ...
                if w == k + 1:
                    extra_paid = 22.5          # ... but one extra tranche is paid
                    schedule_at_extra = _paid_pct(prev)
            if extra_paid and w >= k + 3 and _paid_pct(prev) > schedule_at_extra:
                extra_paid = 0.0               # the municipality withholds the next tranche to compensate
            if scenario == "FAKE_JUMP" and w == k:
                inc = float(rng.uniform(35, 55))
                label, kind = 1, scenario
            if scenario == "REGRESSION" and w == k:
                inc = -float(rng.uniform(15, 30))
                label, kind = 1, scenario
            progress = float(np.clip(prev + inc, 0, 100))
            paid = min(100.0, _paid_pct(prev) + extra_paid)
            if extra_paid:
                label, kind = 1, scenario      # an over-payment is outstanding

            distance = abs(rng.normal(0, 0.35 * RADIUS_M))
            gps_acc = float(rng.uniform(3, 15))
            if scenario == "GHOST_INSPECTION" and w == k:
                distance = float(rng.uniform(3, 20) * RADIUS_M)
                gps_acc = float(rng.uniform(20, 80))
                label, kind = 1, scenario

            rows.append({
                "project_id": f"PRJ-{p:03d}",
                "inspection_id": f"INS-{p:03d}-{w:02d}",
                "milestone_id": None,
                "captured_at": START + timedelta(days=7 * w + float(rng.uniform(-1, 1))),
                "progress_pct": round(progress, 1),
                "paid_pct": round(paid, 1),
                "distance_to_worksite_m": round(distance, 1),
                "worksite_radius_m": RADIUS_M,
                "gps_accuracy_m": round(gps_acc, 1),
                "label": label,
                "anomaly_kind": kind,
            })
    return pd.DataFrame(rows)


def make_votes_dataset(n_voters: int = 1500, n_proposals: int = 30, n_rings: int = 4, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    round_start = datetime(2026, 4, 1, 8, 0, tzinfo=timezone.utc)
    round_minutes = 10 * 24 * 60
    rows, cid = [], 0

    def add(voter, proposal, amount, when, joined, label, kind):
        nonlocal cid
        rows.append({"contribution_id": f"C{cid:05d}", "funding_round_id": "ROUND-1",
                     "proposal_id": f"PROP-{proposal:02d}", "participant_id": voter,
                     "amount_tnd": float(amount), "created_at": when, "account_created_at": joined,
                     "label": label, "anomaly_kind": kind})
        cid += 1

    # honest residents: old accounts, votes spread over 10 days, varied amounts
    for v in range(n_voters):
        age_days = float(rng.lognormal(np.log(400), 0.8))
        if rng.random() < 0.03:
            age_days = float(rng.uniform(0.1, 1.9))  # a few honest NEW residents too
        for prop in rng.choice(n_proposals, size=int(rng.integers(1, 4)), replace=False):
            when = round_start + timedelta(minutes=float(rng.uniform(0, round_minutes)))
            add(f"U{v:05d}", int(prop), rng.choice([5, 10, 20, 50, 100], p=[.3, .3, .2, .15, .05]),
                when, when - timedelta(days=age_days), 0, "")

    # a legitimate community meeting: burst of OLD accounts (must NOT be flagged)
    meeting = round_start + timedelta(days=3, hours=10)
    for m in range(15):
        when = meeting + timedelta(minutes=float(rng.uniform(0, 8)))
        add(f"M{m:03d}", 5, rng.choice([5, 10, 20]), when, when - timedelta(days=float(rng.uniform(60, 2000))), 0, "")

    # sybil rings: brand-new accounts, same proposal, same amount, a few minutes apart
    for r in range(n_rings):
        prop = int(rng.integers(0, n_proposals))
        t0 = round_start + timedelta(minutes=float(rng.uniform(0, round_minutes - 60)))
        slow = r == n_rings - 1  # the last ring is "careful": spread over 3 hours
        for s in range(int(rng.integers(10, 26))):
            when = t0 + timedelta(minutes=float(rng.uniform(0, 180 if slow else 6)))
            add(f"S{r}{s:02d}", prop, 10, when, when - timedelta(days=float(rng.uniform(0.05, 1.5))),
                1, "SLOW_SYBIL_RING" if slow else "SYBIL_RING")
    return pd.DataFrame(rows)
