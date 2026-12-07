"""Evaluate both detectors on synthetic labelled data -> Precision, Recall, F1.

Run from the project root:   python -m ml.evaluate
Writes docs/ml_eval_report.json and docs/ml_eval_report.md
"""
import json
from pathlib import Path

from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score

from . import config as C
from .forecast import backtest
from .synthetic import make_votes_dataset, make_works_dataset
from .vote_detector import SybilVoteDetector
from .works_detector import WorksAnomalyDetector

DOCS = Path(__file__).resolve().parent.parent / "docs"


def metrics(y_true, y_pred) -> dict:
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {
        "precision": round(precision_score(y_true, y_pred, zero_division=0), 3),
        "recall": round(recall_score(y_true, y_pred, zero_division=0), 3),
        "f1": round(f1_score(y_true, y_pred, zero_division=0), 3),
        "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn),
    }


def evaluate() -> dict:
    works = WorksAnomalyDetector().score(make_works_dataset())
    y = works["label"]
    works_report = {
        "rows": len(works), "true_anomalies": int(y.sum()),
        "rules_only": metrics(y, works["rules_any"]),
        "rolling_zscore_only": metrics(y, works["zscore_jump"]),
        "isolation_forest_only": metrics(y, works["iforest_outlier"]),
        "combined": metrics(y, works["is_anomaly"]),
        "recall_by_anomaly_kind": {
            kind: round(float(works.loc[works["anomaly_kind"] == kind, "is_anomaly"].mean()), 3)
            for kind in sorted(k for k in works["anomaly_kind"].unique() if k)
        },
    }

    votes = SybilVoteDetector().score(make_votes_dataset())
    yv = votes["label"]
    votes_report = {
        "rows": len(votes), "true_anomalies": int(yv.sum()),
        "rule_only": metrics(yv, votes["rule_sybil_burst"]),
        "isolation_forest_only": metrics(yv, votes["iforest_outlier"]),
        "combined": metrics(yv, votes["is_anomaly"]),
        "recall_by_anomaly_kind": {
            kind: round(float(votes.loc[votes["anomaly_kind"] == kind, "is_anomaly"].mean()), 3)
            for kind in sorted(k for k in votes["anomaly_kind"].unique() if k)
        },
        "community_meeting_false_alarms": int(votes.loc[votes["participant_id"].str.startswith("M"),
                                                        "is_anomaly"].sum()),
    }
    # held-out: IsolationForest learns "normal" on the training seed, is scored on a NEW seed it never saw
    works_train, works_test = make_works_dataset(seed=7), make_works_dataset(seed=23)
    votes_train, votes_test = make_votes_dataset(seed=11), make_votes_dataset(seed=29)
    wt = WorksAnomalyDetector().score(works_test, fit_on=works_train)
    vt = SybilVoteDetector().score(votes_test, fit_on=votes_train)
    holdout_report = {
        "train_seeds": {"works": 7, "votes": 11}, "test_seeds": {"works": 23, "votes": 29},
        "works": {"rows": len(wt), "true_anomalies": int(wt["label"].sum()),
                  "isolation_forest_only": metrics(wt["label"], wt["iforest_outlier"]),
                  "combined": metrics(wt["label"], wt["is_anomaly"])},
        "votes": {"rows": len(vt), "true_anomalies": int(vt["label"].sum()),
                  "isolation_forest_only": metrics(vt["label"], vt["iforest_outlier"]),
                  "combined": metrics(vt["label"], vt["is_anomaly"])},
    }

    # forecast: time-split backtest on a DIFFERENT seed than the detector data (no look-ahead)
    forecast_report = backtest(make_works_dataset(seed=101), horizon_weeks=4)

    thresholds = {k: v for k, v in vars(C).items() if k.isupper()}
    return {"thresholds": thresholds, "works": works_report, "votes": votes_report,
            "holdout": holdout_report, "forecast": forecast_report}


def to_markdown(r: dict) -> str:
    def table(section, rows):
        out = ["| Method | Precision | Recall | F1 | TP | FP | FN | TN |", "|---|---|---|---|---|---|---|---|"]
        src = r
        for key in section.split("."):
            src = src[key]
        for name in rows:
            m = src[name]
            out.append(f"| {name} | {m['precision']} | {m['recall']} | {m['f1']} | {m['tp']} | {m['fp']} | {m['fn']} "
                       f"| {m['tn']} |")
        return "\n".join(out)

    def confusion(section, name):
        src = r
        for key in section.split("."):
            src = src[key]
        m = src[name]
        return "\n".join(["| | predicted anomaly | predicted normal |", "|---|---|---|",
                          f"| **actual anomaly** | {m['tp']} (TP) | {m['fn']} (FN) |",
                          f"| **actual normal** | {m['fp']} (FP) | {m['tn']} (TN) |"])

    w, v = r["works"], r["votes"]
    return "\n".join([
        "# ML anomaly detection — evaluation report (synthetic data)",
        "",
        f"## Works progress detector ({w['rows']} inspections, {w['true_anomalies']} true anomalies)",
        table("works", ["rules_only", "rolling_zscore_only", "isolation_forest_only", "combined"]),
        "",
        "Recall by anomaly kind: " + ", ".join(f"{k} {x}" for k, x in w["recall_by_anomaly_kind"].items()),
        "",
        f"## Sybil vote detector ({v['rows']} contributions, {v['true_anomalies']} true sybil votes)",
        table("votes", ["rule_only", "isolation_forest_only", "combined"]),
        "",
        "Recall by anomaly kind: " + ", ".join(f"{k} {x}" for k, x in v["recall_by_anomaly_kind"].items()),
        f"False alarms on the legitimate community-meeting burst: {v['community_meeting_false_alarms']}",
        "",
        "Confusion matrix, combined works detector:",
        "",
        confusion("works", "combined"),
        "",
        "Confusion matrix, combined sybil detector:",
        "",
        confusion("votes", "combined"),
        "",
        "## Held-out check (no training on the test data)",
        f"IsolationForest learns normal behaviour on one synthetic dataset (works seed "
        f"{r['holdout']['train_seeds']['works']}, votes seed {r['holdout']['train_seeds']['votes']}) and is scored "
        f"on a NEW dataset it never saw (works seed {r['holdout']['test_seeds']['works']}, votes seed "
        f"{r['holdout']['test_seeds']['votes']}). Rules and z-score have no training step.",
        "",
        f"Works ({r['holdout']['works']['rows']} inspections, {r['holdout']['works']['true_anomalies']} true anomalies):",
        "",
        table("holdout.works", ["isolation_forest_only", "combined"]),
        "",
        f"Votes ({r['holdout']['votes']['rows']} contributions, {r['holdout']['votes']['true_anomalies']} true sybil votes):",
        "",
        table("holdout.votes", ["isolation_forest_only", "combined"]),
        "",
        f"## Progress forecaster (linear pace on the last {r['thresholds']['FORECAST_WINDOW']} inspections)",
        f"Time-split backtest on {r['forecast']['projects_evaluated']} normal projects (seed 101): history = first "
        f"{int(r['forecast']['history_share'] * 100)} % of inspections, predict progress {r['forecast']['horizon_weeks']} weeks later.",
        "",
        "| Method | MAE (points) | Within 5 points |",
        "|---|---|---|",
        f"| linear pace forecast | {r['forecast']['mae_pp']} | {r['forecast']['within_5pp_share']} |",
        f"| baseline: last value | {r['forecast']['baseline_last_value_mae_pp']} | - |",
        "",
        "## Limitations",
        "- The data is synthetic: real municipal data would change the numbers. Thresholds are in ml/config.py.",
        "- Rules only see one signal at a time; IsolationForest sees combinations but is less explainable.",
        "- A slow, careful sybil ring is harder to catch than a burst: it relies on the new-account signal.",
        "- GPS can be spoofed: a location inside the radius is a signal, never a proof of completed works.",
        "- Every anomaly is OPEN for human review: the detector never blocks money by itself.",
        "- The forecaster assumes a constant pace; weather, permits or a new crew change it. It is advisory only.",
    ])


if __name__ == "__main__":
    report = evaluate()
    DOCS.mkdir(exist_ok=True)
    (DOCS / "ml_eval_report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (DOCS / "ml_eval_report.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
