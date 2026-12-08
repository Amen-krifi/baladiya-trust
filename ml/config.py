"""All ML thresholds in ONE place, so they can be changed live during the defense."""

DETECTOR_VERSION = "1.0.0"

# ---------------------------------------------------------------- works (public-works progress)
LAG_CRITICAL_PP = 20.0      # paid % - progress % above this -> CRITICAL (professor's threshold)
LAG_MEDIUM_PP = 10.0        # above this -> MEDIUM
REGRESSION_PP = 10.0        # reported progress going DOWN by more than this -> MEDIUM
Z_WINDOW = 5                # rolling window (number of previous inspections of the same project)
Z_MIN_PERIODS = 3           # need at least this many previous inspections to compute a z-score
Z_THRESHOLD = 4.0           # z above this -> sudden UPWARD jump (drops are handled by the regression rule)
Z_STD_FLOOR = 2.5           # minimum std (percentage points) so a very regular project does not explode the z-score
IF_CONTAMINATION = 0.03     # IsolationForest: expected share of anomalies
IF_RANDOM_STATE = 42

# ---------------------------------------------------------------- votes (sybil / duplicate patterns)
SYBIL_WINDOW_MINUTES = 10   # votes to the same proposal within +/- 5 minutes form a "burst"
SYBIL_MIN_BURST = 8         # a burst of at least this many votes ...
NEW_ACCOUNT_DAYS = 2.0      # ... made mostly by accounts younger than this ...
NEW_ACCOUNT_SHARE = 0.7     # ... (at least 70 % of the burst) -> SYBIL_BURST
SAME_AMOUNT_SHARE = 0.8     # identical amounts in the burst make it more suspicious
VOTE_IF_CONTAMINATION = 0.03

# ---------------------------------------------------------------- forecast (progress pace -> completion date)
FORECAST_WINDOW = 6                 # fit the pace on the last N inspections of the project
FORECAST_MIN_POINTS = 3             # fewer inspections -> INSUFFICIENT_DATA
FORECAST_STALL_PACE_PCT_PER_DAY = 0.05   # under ~0.35 points/week the works are considered STALLED
FORECAST_LATE_DAYS = 14             # predicted delay up to this many days -> AT_RISK, beyond -> LATE
