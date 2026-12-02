"""Compare each chip week with holding the supplied squad at fixed prices."""
import numpy as np


def compare_weeks(team, players, points, minutes, weeks, rules, solve, lineup):
    ids = [p["id"] for p in players]
    owned = [ids.index(i) for i in team["ids"]]
    prices = team.get("sale_prices", {})
    funded = team.get("bank") is not None and all(str(i) in prices for i in team["ids"])
    pos = np.array([p["element_type"] - 1 for p in players])
    eligible = np.array([bool(p.get("can_transact", True)) and not p.get("removed") for p in players])
    eligible[owned] = True
    means = np.array([x.mean(axis=0) for x in points])
    baseline = [lineup(owned, p, m, pos) for p, m in zip(points, minutes)]
    codes = {"freehit":"free_hit", "wildcard":"wildcard", "3xc":"triple_captain", "bboost":"bench_boost"}
    remaining = team.get("available_chips")
    rows = []
    for j, gw in enumerate(weeks):
        valid = {codes[r["name"]] for r in rules if r["name"] in codes and r["start_event"] <= gw <= r["stop_event"]}
        if remaining is not None:
            valid &= set(remaining)
        for chip in sorted(valid):
            sim, data = baseline[j]
            if chip in ("free_hit", "wildcard"):
                if not funded:
                    continue
                sales = [prices[str(ids[i])] for i in owned]
                end = len(weeks) if chip == "wildcard" else j + 1
                roster = solve(players, means[j:end], pos, eligible, owned, sales,
                               team["bank"] + sum(sales), None)
                if roster is None:
                    continue
                gain = sum(0.84**(k-j)*(lineup(roster, points[k], minutes[k], pos)[0].mean()
                           - baseline[k][0].mean()) for k in range(j, end))
            else:
                gain = data[chip + "_gain"]
            rows.append(dict(chip=chip, gw=gw, gain=round(float(gain), 2),
                             horizon_gain=round(float(gain)*0.84**j, 2)))
    return dict(weeks=rows, best_week={c:max((r for r in rows if r["chip"]==c),
                key=lambda r:r["horizon_gain"])["gw"] for c in sorted({r["chip"] for r in rows})},
                availability_confirmed=remaining is not None, budget_complete=funded)
