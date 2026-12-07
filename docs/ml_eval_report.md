# ML anomaly detection — evaluation report (synthetic data)

## Works progress detector (1117 inspections, 63 true anomalies)
| Method | Precision | Recall | F1 | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|
| rules_only | 0.955 | 0.667 | 0.785 | 42 | 2 | 21 | 1052 |
| rolling_zscore_only | 1.0 | 0.143 | 0.25 | 9 | 0 | 54 | 1054 |
| isolation_forest_only | 1.0 | 0.54 | 0.701 | 34 | 0 | 29 | 1054 |
| combined | 0.962 | 0.81 | 0.879 | 51 | 2 | 12 | 1052 |

Recall by anomaly kind: FAKE_JUMP 1.0, GHOST_INSPECTION 1.0, REGRESSION 1.0, STALL_PAID 0.676

## Sybil vote detector (3173 contributions, 84 true sybil votes)
| Method | Precision | Recall | F1 | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|
| rule_only | 1.0 | 0.702 | 0.825 | 59 | 0 | 25 | 3089 |
| isolation_forest_only | 0.961 | 0.881 | 0.919 | 74 | 3 | 10 | 3086 |
| combined | 0.961 | 0.881 | 0.919 | 74 | 3 | 10 | 3086 |

Recall by anomaly kind: SLOW_SYBIL_RING 0.6, SYBIL_RING 1.0
False alarms on the legitimate community-meeting burst: 0

Confusion matrix, combined works detector:

| | predicted anomaly | predicted normal |
|---|---|---|
| **actual anomaly** | 51 (TP) | 12 (FN) |
| **actual normal** | 2 (FP) | 1052 (TN) |

Confusion matrix, combined sybil detector:

| | predicted anomaly | predicted normal |
|---|---|---|
| **actual anomaly** | 74 (TP) | 10 (FN) |
| **actual normal** | 3 (FP) | 3086 (TN) |

## Held-out check (no training on the test data)
IsolationForest learns normal behaviour on one synthetic dataset (works seed 7, votes seed 11) and is scored on a NEW dataset it never saw (works seed 23, votes seed 29). Rules and z-score have no training step.

Works (1121 inspections, 63 true anomalies):

| Method | Precision | Recall | F1 | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|
| isolation_forest_only | 1.0 | 0.46 | 0.63 | 29 | 0 | 34 | 1058 |
| combined | 0.909 | 0.794 | 0.847 | 50 | 5 | 13 | 1053 |

Votes (3074 contributions, 55 true sybil votes):

| Method | Precision | Recall | F1 | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|
| isolation_forest_only | 0.81 | 0.855 | 0.832 | 47 | 11 | 8 | 3008 |
| combined | 0.81 | 0.855 | 0.832 | 47 | 11 | 8 | 3008 |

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