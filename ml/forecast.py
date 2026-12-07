"""Public-works progress forecasting (Track 4 "ML Anomaly/Forecasting Module").

Question answered: "at the current pace, when will this worksite be finished, and is it late?"

Method (simple and explainable on purpose, like the anomaly rules):
  * take the last `window` inspections of a project (default 6),
  * fit a straight line  progress% = a + b * days  (least squares, numpy.polyfit),
  * b is the pace in percentage points per day; the line is extended to 100 %,
  * compare the predicted completion date with the project's target end date.

The forecast is ADVISORY: it informs the auditor and the agent's recommendation, it never
blocks or releases money. Thresholds are in ml/config.py.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import config as C

FORECAST_VERSION = "1.0.0"

STATUS_COMPLETED = "COMPLETED"
STATUS_ON_TRACK = "ON_TRACK"
STATUS_AT_RISK = "AT_RISK"
STATUS_LATE = "LATE"
STATUS_STALLED = "STALLED"
STATUS_NO_TARGET = "NO_TARGET_DATE"
STATUS_INSUFFICIENT = "INSUFFICIENT_DATA"


def _to_utc(value) -> datetime:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert("UTC").to_pydatetime()


def _to_date(value) -> date | None:
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NaT:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return pd.Timestamp(value).date()
    except (ValueError, TypeError):
        return None


class ProgressForecaster:
    """Linear pace forecast of physical progress for ONE project."""

    def __init__(self, window: int = C.FORECAST_WINDOW, min_points: int = C.FORECAST_MIN_POINTS):
        self.window = window
        self.min_points = min_points

    def fit_pace(self, captured_at, progress_pct) -> tuple[float, float, float, datetime]:
        """Return (intercept %, pace %/day, r2, t0) fitted on the last `window` points."""
        times = [_to_utc(t) for t in captured_at]
        order = np.argsort(times)
        times = [times[i] for i in order][-self.window:]
        y = np.asarray(progress_pct, dtype=float)[order][-self.window:]
        t0 = times[0]
        x = np.array([(t - t0).total_seconds() / 86400.0 for t in times])
        if np.ptp(x) == 0:
            return float(y[-1]), 0.0, 0.0, t0
        slope, intercept = np.polyfit(x, y, 1)
        pred = intercept + slope * x
        ss_res = float(((y - pred) ** 2).sum())
        ss_tot = float(((y - y.mean()) ** 2).sum())
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
        return float(intercept), float(slope), r2, t0

    def predict_progress(self, captured_at, progress_pct, at) -> float:
        """Predicted progress % at time `at` (clipped to the last observed value .. 100)."""
        intercept, slope, _, t0 = self.fit_pace(captured_at, progress_pct)
        days = (_to_utc(at) - t0).total_seconds() / 86400.0
        last = float(np.asarray(progress_pct, dtype=float)[np.argsort([_to_utc(t) for t in captured_at])][-1])
        return float(np.clip(intercept + slope * days, min(last, 100.0), 100.0))

    def forecast(self, inspections, target_end_date=None, project_id: str | None = None) -> dict:
        """Forecast for one project.

        inspections: list of dicts or DataFrame with `captured_at` and `progress_pct`.
        target_end_date: date / ISO string / None.
        """
        df = pd.DataFrame(inspections)
        result = {"project_id": project_id, "forecast_version": FORECAST_VERSION, "method": "linear_pace_last_window",
                  "window": self.window, "points_used": 0, "latest_progress_pct": None,
                  "pace_pct_per_week": None, "r2": None, "predicted_completion_date": None,
                  "target_end_date": None, "days_late": None, "status": STATUS_INSUFFICIENT,
                  "explanation": "", "advisory_only": True}
        target = _to_date(target_end_date)
        result["target_end_date"] = target.isoformat() if target else None
        if df.empty or "captured_at" not in df or "progress_pct" not in df:
            result["explanation"] = "No inspection yet: progress cannot be forecast."
            return result

        df = df.assign(_t=[_to_utc(t) for t in df["captured_at"]]).sort_values("_t")
        latest = float(df["progress_pct"].iloc[-1])
        last_seen = df["_t"].iloc[-1]
        result["latest_progress_pct"] = round(latest, 1)
        used = df.tail(self.window)
        result["points_used"] = int(len(used))

        if latest >= 100.0:
            result.update(status=STATUS_COMPLETED, predicted_completion_date=last_seen.date().isoformat(),
                          explanation="The works are reported 100 % complete.")
            if target:
                result["days_late"] = (last_seen.date() - target).days
            return result
        if len(used) < self.min_points:
            result["explanation"] = (f"Only {len(used)} inspection(s); at least {self.min_points} are needed "
                                     "to estimate a pace.")
            return result

        _, slope, r2, _ = self.fit_pace(used["captured_at"], used["progress_pct"])
        result["pace_pct_per_week"] = round(slope * 7, 2)
        result["r2"] = round(r2, 3)

        if slope <= C.FORECAST_STALL_PACE_PCT_PER_DAY:
            result.update(status=STATUS_STALLED,
                          explanation=(f"Progress is flat at {latest:.0f}% over the last {len(used)} inspections "
                                       f"(pace {slope * 7:.1f} points/week): no completion date can be projected."))
            return result

        days_needed = (100.0 - latest) / slope
        predicted = (last_seen + timedelta(days=days_needed)).date()
        result["predicted_completion_date"] = predicted.isoformat()

        if not target:
            result.update(status=STATUS_NO_TARGET,
                          explanation=(f"At {slope * 7:.1f} points/week the works would finish around "
                                       f"{predicted.isoformat()} (no target date to compare with)."))
            return result

        days_late = (predicted - target).days
        result["days_late"] = days_late
        if days_late <= 0:
            status = STATUS_ON_TRACK
        elif days_late <= C.FORECAST_LATE_DAYS:
            status = STATUS_AT_RISK
        else:
            status = STATUS_LATE
        result["status"] = status
        when = f"{-days_late} days early" if days_late < 0 else ("on time" if days_late == 0 else f"{days_late} days late")
        result["explanation"] = (f"At {slope * 7:.1f} points/week ({latest:.0f}% done) the works would finish around "
                                 f"{predicted.isoformat()}, {when} against the target {target.isoformat()}.")
        return result


def backtest(df: pd.DataFrame, horizon_weeks: int = 4, history_share: float = 0.6,
             forecaster: ProgressForecaster | None = None) -> dict:
    """Time-split evaluation on labelled synthetic data (no look-ahead).

    For every NORMAL project: keep the first `history_share` of its inspections as history,
    predict the progress `horizon_weeks` later, compare with what was really reported.
    Baseline = "nothing changes" (last observed value). Metric = mean absolute error in points.
    """
    fc = forecaster or ProgressForecaster()
    normal = df.groupby("project_id").filter(lambda g: int(g["label"].sum()) == 0 and
                                             (g["anomaly_kind"] == "").all())
    errors, naive = [], []
    for _, g in normal.groupby("project_id"):
        g = g.sort_values("captured_at")
        cut = max(fc.min_points, int(len(g) * history_share))
        target_idx = cut - 1 + horizon_weeks
        if target_idx >= len(g):
            continue
        hist, actual = g.iloc[:cut], g.iloc[target_idx]
        pred = fc.predict_progress(hist["captured_at"], hist["progress_pct"], actual["captured_at"])
        errors.append(abs(pred - float(actual["progress_pct"])))
        naive.append(abs(float(hist["progress_pct"].iloc[-1]) - float(actual["progress_pct"])))
    return {
        "projects_evaluated": len(errors),
        "horizon_weeks": horizon_weeks,
        "history_share": history_share,
        "mae_pp": round(float(np.mean(errors)), 2) if errors else None,
        "baseline_last_value_mae_pp": round(float(np.mean(naive)), 2) if naive else None,
        "within_5pp_share": round(float(np.mean(np.array(errors) <= 5.0)), 3) if errors else None,
    }
