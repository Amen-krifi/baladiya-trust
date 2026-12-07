# ML anomaly detection — evaluation report (synthetic data)

## Works progress detector (1117 inspections, 63 true anomalies)
| Method | Precision | Recall | F1 | TP | FP | FN |
|---|---|---|---|---|---|---|
| rules_only | 0.955 | 0.667 | 0.785 | 42 | 2 | 21 |
| rolling_zscore_only | 1.0 | 0.143 | 0.25 | 9 | 0 | 54 |
| isolation_forest_only | 1.0 | 0.54 | 0.701 | 34 | 0 | 29 |
| combined | 0.962 | 0.81 | 0.879 | 51 | 2 | 12 |

Recall by anomaly kind: FAKE_JUMP 1.0, GHOST_INSPECTION 1.0, REGRESSION 1.0, STALL_PAID 0.676

## Sybil vote detector (3173 contributions, 84 true sybil votes)
| Method | Precision | Recall | F1 | TP | FP | FN |
|---|---|---|---|---|---|---|
| rule_only | 1.0 | 0.702 | 0.825 | 59 | 0 | 25 |
| isolation_forest_only | 0.961 | 0.881 | 0.919 | 74 | 3 | 10 |
| combined | 0.961 | 0.881 | 0.919 | 74 | 3 | 10 |

Recall by anomaly kind: SLOW_SYBIL_RING 0.6, SYBIL_RING 1.0
False alarms on the legitimate community-meeting burst: 0

## Progress forecaster (linear pace on the last 6 inspections)
Time-split backtest on 52 normal projects (seed 101): history = first 60 % of inspections, predict progress 4 weeks later.

| Method | MAE (points) | Within 5 points |
|---|---|---|
| linear pace forecast | 4.24 | 0.615 |
| baseline: last value | 29.4 | - |

## Limitations
- The data is synthetic: real municipal data would change the numbers. Thresholds are in ml/config.py.
- Rules only see one signal at a time; IsolationForest sees combinations but is less explainable.
- A slow, careful sybil ring is harder to catch than a burst: it relies on the new-account signal.
- GPS can be spoofed: a location inside the radius is a signal, never a proof of completed works.
- Every anomaly is OPEN for human review: the detector never blocks money by itself.
- The forecaster assumes a constant pace; weather, permits or a new crew change it. It is advisory only.