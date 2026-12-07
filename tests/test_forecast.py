"""Tests for the public-works progress forecaster (ml/forecast.py) and its MCP tool."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from ml import config as C
from ml.evaluate import evaluate
from ml.forecast import (STATUS_AT_RISK, STATUS_COMPLETED, STATUS_INSUFFICIENT, STATUS_LATE, STATUS_NO_TARGET,
                         STATUS_ON_TRACK, STATUS_STALLED, ProgressForecaster, backtest)
from ml.synthetic import make_works_dataset

T0 = datetime(2026, 9, 7, 9, 0, tzinfo=timezone.utc)


def weekly(progress):
    return [{"captured_at": (T0 + timedelta(days=7 * w)).isoformat(), "progress_pct": p}
            for w, p in enumerate(progress)]


def test_pace_and_completion_date_on_a_regular_worksite():
    # 10 points per week, 50 % done at week 5 -> 100 % five weeks later (week 10)
    out = ProgressForecaster().forecast(weekly([0, 10, 20, 30, 40, 50]), target_end_date=T0 + timedelta(days=84))
    assert out["pace_pct_per_week"] == pytest.approx(10.0)
    assert out["r2"] == pytest.approx(1.0)
    assert out["predicted_completion_date"] == (T0 + timedelta(days=70)).date().isoformat()
    assert out["status"] == STATUS_ON_TRACK and out["days_late"] == -14
    assert out["advisory_only"] is True


def test_late_and_at_risk_thresholds():
    fc = ProgressForecaster()
    progress = weekly([0, 10, 20, 30, 40, 50])          # finishes at day 70
    at_risk = fc.forecast(progress, target_end_date=(T0 + timedelta(days=70 - C.FORECAST_LATE_DAYS)).date())
    late = fc.forecast(progress, target_end_date=(T0 + timedelta(days=70 - C.FORECAST_LATE_DAYS - 1)).date())
    assert at_risk["status"] == STATUS_AT_RISK and at_risk["days_late"] == C.FORECAST_LATE_DAYS
    assert late["status"] == STATUS_LATE and late["days_late"] == C.FORECAST_LATE_DAYS + 1


def test_uses_only_the_recent_window():
    # fast start then a slowdown: the last 6 inspections (2 points/week) decide the pace
    fc = ProgressForecaster(window=6)
    out = fc.forecast(weekly([0, 20, 40, 50, 52, 54, 56, 58, 60]))
    assert out["pace_pct_per_week"] == pytest.approx(2.0, abs=0.01)
    assert out["status"] == STATUS_NO_TARGET and out["points_used"] == 6


def test_stalled_completed_and_insufficient_data():
    fc = ProgressForecaster()
    stalled = fc.forecast(weekly([10, 30, 48, 48, 48, 48, 48, 48, 48]), target_end_date=date(2027, 1, 1))
    done = fc.forecast(weekly([40, 70, 100]), target_end_date=date(2026, 12, 1))
    few = fc.forecast(weekly([0, 10]))
    empty = fc.forecast([])
    assert stalled["status"] == STATUS_STALLED and stalled["predicted_completion_date"] is None
    assert done["status"] == STATUS_COMPLETED
    assert few["status"] == STATUS_INSUFFICIENT and empty["status"] == STATUS_INSUFFICIENT


def test_unsorted_input_and_naive_datetimes_are_handled():
    rows = weekly([0, 10, 20, 30])[::-1]
    for r in rows:
        r["captured_at"] = r["captured_at"].replace("+00:00", "")
    out = ProgressForecaster().forecast(rows)
    assert out["latest_progress_pct"] == 30.0 and out["pace_pct_per_week"] == pytest.approx(10.0)


def test_backtest_beats_the_naive_baseline_and_is_reproducible():
    a = backtest(make_works_dataset(seed=101), horizon_weeks=4)
    b = backtest(make_works_dataset(seed=101), horizon_weeks=4)
    assert a == b                                            # same seed -> same numbers
    assert a["projects_evaluated"] >= 30
    assert a["mae_pp"] < a["baseline_last_value_mae_pp"]     # better than "nothing changes"


def test_forecast_is_part_of_the_evaluation_report():
    report = evaluate()
    assert {"mae_pp", "baseline_last_value_mae_pp", "within_5pp_share"} <= set(report["forecast"])
    json.dumps(report, default=str)


# ---------------------------------------------------------------- through the MCP protocol
try:
    from mcp import Client  # MCP SDK v2
except ImportError:  # pragma: no cover
    Client = None


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _data(result):
    assert not result.is_error, result.content[0].text
    return result.structured_content if result.structured_content is not None else json.loads(result.content[0].text)


@pytest.mark.anyio
@pytest.mark.skipif(Client is None, reason="needs MCP SDK v2")
async def test_mcp_forecast_tool_and_tranche_check_include_the_forecast():
    from mcp_server.baladiya_treasury_mcp import mcp
    async with Client(mcp) as client:
        road = _data(await client.call_tool("forecast_project_completion", {"project_id": "PRJ-ROAD-01"}))
        light = _data(await client.call_tool("forecast_project_completion", {"project_id": "PRJ-LIGHT-01"}))
        check = _data(await client.call_tool("check_tranche_against_progress", {"project_id": "PRJ-ROAD-01"}))
        unknown = await client.call_tool("forecast_project_completion", {"project_id": "NOPE"})
    assert road["status"] == STATUS_LATE and road["days_late"] > C.FORECAST_LATE_DAYS
    assert light["status"] == STATUS_ON_TRACK
    assert check["forecast"]["status"] == STATUS_LATE
    assert unknown.is_error
