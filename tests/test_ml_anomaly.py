"""Unit tests for the ML anomaly detectors (works progress + sybil votes)."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from ml.evaluate import evaluate
from ml.vote_detector import SybilVoteDetector
from ml.works_detector import WorksAnomalyDetector

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
ANOMALY_EVENT_FIELDS = {"event_id", "project_id", "inspection_id", "milestone_id", "funding_round_id",
                        "detector_name", "detector_version", "anomaly_type", "severity", "score",
                        "features_summary", "explanation", "detected_at", "review_status"}


def project(progress, paid, distance=None, radius=500):
    """One small project, one inspection per week. Less than 20 rows -> only rules + z-score run."""
    distance = distance or [100] * len(progress)
    return pd.DataFrame([{
        "project_id": "PRJ-1", "inspection_id": f"INS-{w}", "milestone_id": None,
        "captured_at": T0 + timedelta(days=7 * w), "progress_pct": pr, "paid_pct": pa,
        "distance_to_worksite_m": dist, "worksite_radius_m": radius, "gps_accuracy_m": 5.0,
    } for w, (pr, pa, dist) in enumerate(zip(progress, paid, distance))])


def types(events):
    return [e["anomaly_type"] for e in events]


# ---------------------------------------------------------------- works detector
def test_normal_project_raises_no_alarm():
    events = WorksAnomalyDetector().detect(project([7, 15, 22, 30, 37, 45], [10, 10, 10, 10, 32.5, 32.5]))
    assert events == []


def test_lag_above_20_points_is_critical():
    events = WorksAnomalyDetector().detect(project([7, 15, 22, 30], [10, 10, 10, 55]))  # 55 - 30 = 25
    assert types(events) == ["PROGRESS_LAG_CRITICAL"]
    assert events[0]["severity"] == "CRITICAL"
    assert "Freeze" in events[0]["explanation"]


def test_lag_between_10_and_20_points_is_medium():
    events = WorksAnomalyDetector().detect(project([7, 15, 22, 30], [10, 10, 10, 45]))  # 45 - 30 = 15
    assert types(events) == ["PROGRESS_LAG_MEDIUM"]
    assert events[0]["severity"] == "MEDIUM"


def test_inspection_far_from_worksite():
    events = WorksAnomalyDetector().detect(project([7, 15, 22], [10, 10, 10], distance=[100, 2000, 100]))
    assert types(events) == ["OUTSIDE_WORKSITE"]


def test_sudden_jump_detected_by_rolling_zscore():
    events = WorksAnomalyDetector().detect(project([7, 14, 21, 28, 35, 80], [10, 10, 10, 32.5, 32.5, 32.5]))
    assert types(events) == ["SUDDEN_PROGRESS_JUMP"]
    assert events[0]["features_summary"]["zscore"] > 4


def test_progress_going_down():
    events = WorksAnomalyDetector().detect(project([7, 15, 22, 30, 12], [10, 10, 10, 10, 10]))
    assert types(events) == ["PROGRESS_REGRESSION"]


def test_most_serious_reason_wins_but_all_are_reported():
    # progress drops to 12 % while 32.5 % is paid: regression AND a 20.5-point lag
    events = WorksAnomalyDetector().detect(project([7, 15, 22, 30, 12], [10, 10, 10, 32.5, 32.5]))
    assert types(events) == ["PROGRESS_LAG_CRITICAL"]
    assert {"rule_lag_critical", "rule_regression"} <= set(events[0]["features_summary"]["detectors_fired"])


def test_events_match_the_anomalyevent_model():
    event = WorksAnomalyDetector().detect(project([7, 15, 22, 30], [10, 10, 10, 55]))[0]
    assert set(event) == ANOMALY_EVENT_FIELDS
    assert event["review_status"] == "OPEN"  # a human always reviews


# ---------------------------------------------------------------- vote detector
def votes(n_new_burst=0, n_old_burst=0, n_old_spread=30):
    rows = []
    for i in range(n_new_burst):        # brand-new accounts, same proposal, same amount, within 3 minutes
        when = T0 + timedelta(minutes=0.3 * i)
        rows.append(("S", i, "PROP-1", 10.0, when, when - timedelta(hours=5)))
    for i in range(n_old_burst):        # community meeting: old accounts, varied amounts
        when = T0 + timedelta(minutes=0.5 * i)
        rows.append(("M", i, "PROP-1", [5.0, 10.0, 20.0][i % 3], when, when - timedelta(days=400)))
    for i in range(n_old_spread):       # normal residents over several days
        when = T0 + timedelta(hours=7 * i)
        rows.append(("U", i, f"PROP-{i % 4}", 20.0, when, when - timedelta(days=300)))
    return pd.DataFrame([{
        "contribution_id": f"{p}{i}", "funding_round_id": "ROUND-1", "proposal_id": prop,
        "participant_id": f"{p}{i}", "amount_tnd": amt, "created_at": when, "account_created_at": joined,
    } for p, i, prop, amt, when, joined in rows])


def test_sybil_burst_of_new_accounts_is_flagged():
    events = SybilVoteDetector().detect(votes(n_new_burst=10))
    assert len(events) == 10
    assert set(types(events)) == {"SYBIL_BURST"}
    assert events[0]["severity"] == "HIGH"           # same amount everywhere
    assert events[0]["project_id"] is None and events[0]["funding_round_id"] == "ROUND-1"


def test_community_meeting_of_old_accounts_is_not_flagged():
    assert SybilVoteDetector().detect(votes(n_old_burst=12)) == []


def test_vote_events_contain_no_participant_id():
    event = SybilVoteDetector().detect(votes(n_new_burst=10))[0]
    assert set(event) == ANOMALY_EVENT_FIELDS
    assert "participant_id" not in event["features_summary"]


# ---------------------------------------------------------------- evaluation (Precision / Recall / F1)
@pytest.fixture(scope="module")
def report():
    return evaluate()


def test_combined_works_detector_is_better_than_each_part(report):
    w = report["works"]
    assert w["combined"]["f1"] >= 0.75
    assert w["combined"]["f1"] >= max(w["rules_only"]["f1"], w["rolling_zscore_only"]["f1"],
                                      w["isolation_forest_only"]["f1"])


def test_vote_detector_quality(report):
    v = report["votes"]
    assert v["combined"]["f1"] >= 0.8
    assert v["community_meeting_false_alarms"] == 0


# ---------------------------------------------------------------- held-out evaluation + confusion matrix
def test_held_out_evaluation_and_full_confusion_matrix():
    from ml.evaluate import evaluate

    r = evaluate()
    for section in ("works", "votes"):
        m = r["holdout"][section]["combined"]
        assert set(m) >= {"tp", "fp", "fn", "tn", "precision", "recall", "f1"}
        assert m["tp"] + m["fp"] + m["fn"] + m["tn"] == r["holdout"][section]["rows"]
        assert m["f1"] >= 0.75                 # still useful on data the model never saw
    assert r["holdout"]["train_seeds"]["works"] != r["holdout"]["test_seeds"]["works"]


def test_fit_on_other_data_changes_only_the_isolation_forest():
    from ml.synthetic import make_works_dataset
    from ml.works_detector import WorksAnomalyDetector

    train, test = make_works_dataset(seed=7), make_works_dataset(seed=23)
    same = WorksAnomalyDetector().score(test)
    held = WorksAnomalyDetector().score(test, fit_on=train)
    assert (same["rules_any"] == held["rules_any"]).all()      # rules have no training step
    assert (same["zscore_jump"] == held["zscore_jump"]).all()
