# Forecast accuracy

| Season | GW | Forecast UTC | Official deadline UTC | Players in snapshot | Status | Points MAE | Brier (6+ points) |
|---|---:|---|---|---:|---|---:|---:|
| 2026/27 | 13 | Dec 1, 18:25:33 | Dec 1, 18:30 | 675 | [Scored · 675 evaluated](GW13-2026-score.json) | 0.9970 | 0.0565 |
| 2026/27 | [14](GW14-2026.json.gz) | Dec 4, 18:03:03 | Dec 5, 11:00 | 677 | [Scored · 677 evaluated](GW14-2026-score.json) | 1.1071 | 0.0659 |
| 2026/27 | [15](GW15-2026.json.gz) | Dec 11, 17:38:18 | Dec 12, 13:30 | 679 | [Scored · 679 evaluated](GW15-2026-score.json) | 1.1474 | 0.0687 |
| 2026/27 | [16](GW16-2026.json.gz) | Dec 18, 17:38:18 | Dec 19, 11:00 | 683 | [Scored · 683 evaluated](GW16-2026-score.json) | 1.0612 | 0.0669 |
| 2026/27 | [17](GW17-2026.json.gz) | Dec 25, 17:38:00 | Dec 26, 11:00 | 686 | Awaiting final FPL results | — | — |

The [GW13 forecast](GW13-2026.json.gz) was recovered from a saved pre-deadline run and published here after the deadline. It contains player-level predictions only. Future rounds should be committed before their deadlines. Keep the first published snapshot for each round immutable.

After FPL marks a round finished, decompress its JSON and run:

```sh
python fpl.py score --snapshot forecast.json --output results.json
```

MAE is the average absolute error in points. Brier measures squared probability error for scoring six or more points. Lower values are better. Evaluate selectable players matched to official results. The score output includes interval coverage, both models' errors on shared observations, and the predicted and observed rates of reaching 60 minutes in a fixture by probability band. Publish per-round denominators and calibration counts alongside results. Blank result cells indicate pending evaluation.
