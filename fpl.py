#!/usr/bin/env python3
"""Live FPL forecast, independent squad plans, and rolling historical benchmarks."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timedelta, timezone
import io
import json
import math
from pathlib import Path
import re
import unicodedata
from urllib.request import Request, urlopen

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from chips import compare_weeks
from market import audit, incorporate
from strategy import rotation, challenger, route

API = "https://fantasy.premierleague.com/api/"
ARCHIVE = ("https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/"
           "master/data/{}/gws/merged_gw.csv")
POSITIONS = ("GK", "DEF", "MID", "FWD")
QUOTAS = (2, 5, 5, 3)
MINIMUM = (1, 3, 2, 1)
MAXIMUM = (1, 5, 5, 3)
GOAL = (10, 6, 5, 4)
CLEAN = (4, 4, 1, 0)
METRICS = ("expected_goals", "expected_assists", "saves", "yellow_cards",
           "red_cards", "bonus")


def fetch(url):
    for _ in range(2):
        try:
            request = Request(url, headers={"User-Agent": "MrZSquad/1.0"})
            with urlopen(request, timeout=15) as response:
                return response.read()
        except OSError as error:
            last_error = error
    raise last_error


def live(path):
    return json.loads(fetch(API + path))


def number(row, key):
    return float(row.get(key) or 0)


def normal(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", text)


def season_label(year):
    return f"{year}-{(year + 1) % 100:02}"


def archive(season):
    return list(csv.DictReader(io.StringIO(fetch(ARCHIVE.format(season)).decode("utf-8-sig"))))


def historical_rows(year, warnings):
    data = {}
    for old_year in (year - 2, year - 1):
        label = season_label(old_year)
        try:
            data[label] = archive(label)
        except (OSError, UnicodeError, csv.Error) as error:
            warnings.append(f"{label} archive unavailable: {error}")
    return data


def history_by_player(archives):
    output = []
    for rows in archives.values():
        by_name = defaultdict(lambda: defaultdict(list))
        for row in rows:
            position = row["position"]
            if position in POSITIONS:
                key = (normal(row["name"]), POSITIONS.index(position))
                by_name[key][row["element"]].append(row)
        output.append({key: next(iter(groups.values()))
                       for key, groups in by_name.items() if len(groups) == 1})
    return output


def recency(minutes, rows, metric, prior, weight):
    exposure = sum(w * m / 90 for w, m in zip(weight, minutes))
    events = sum(w * number(row, metric) for w, row in zip(weight, rows))
    return (events + 3 * prior) / (exposure + 3)


def profile(player, current, past, upcoming, override):
    pos = player["element_type"] - 1
    key = (normal(player["first_name"] + " " + player["second_name"]), pos)
    recent = current[-8:]
    n = len(recent)
    weights = np.exp(np.linspace(-0.7, 0, n))
    starts = [number(row, "starts") > 0 for row in recent]
    played = [number(row, "minutes") > 0 for row in recent]
    p_start = (0.48 + sum(weights * starts)) / (1.7 + sum(weights))
    p_sub = (0.24 + sum(weights * (np.asarray(played, bool) & ~np.asarray(starts, bool)))) / (1.7 + sum(weights))
    if not n and sum(number(row, "minutes") for hist in past for row in hist.get(key, ())) > 1200:
        p_start = 0.42
    start_min = [number(r, "minutes") for r, start in zip(recent, starts) if start]
    sub_min = [number(r, "minutes") for r, start in zip(recent, starts)
               if not start and number(r, "minutes") > 0]
    state = dict(p_start=p_start, p_sub=p_sub,
                 start_minutes=(83 + sum(start_min)) / (1 + len(start_min)),
                 sub_minutes=(19 + sum(sub_min)) / (1 + len(sub_min)))
    if not (n or any(hist.get(key) for hist in past)) and not player.get("news"):
        state.update(p_start=0.05, p_sub=0.08)
    chance = player.get("chance_of_playing_next_round")
    if upcoming and chance is not None:
        factor = min(1, chance / 100 / max(0.001, state["p_start"] + state["p_sub"]))
        state["p_start"] *= factor
        state["p_sub"] *= factor
    if player.get("status") in {"u", "n"} or player.get("removed"):
        state.update(p_start=0, p_sub=0)
    state.update({key: override[key] for key in state.keys() & override.keys()})
    if (min(state["p_start"], state["p_sub"]) < 0
            or state["p_start"] + state["p_sub"] > 1.000001
            or any(not 0 < state[key] <= 90 for key in ("start_minutes", "sub_minutes"))):
        raise ValueError(f"Invalid minutes override for player {player['id']}")
    rows = []
    weight = []
    for j, hist in enumerate(reversed(past)):
        old_rows = hist.get(key, ())
        rows.extend(old_rows)
        weight.extend([0.27 / (j + 1)] * len(old_rows))
    rows.extend(current)
    weight.extend(np.exp(np.linspace(-1.1, 0, len(current))))
    minutes = [number(row, "minutes") for row in rows]
    priors = ((0.003, 0.008, 2.8, 0.07, 0.006, 0.25),
              (0.06, 0.07, 0, 0.15, 0.008, 0.32),
              (0.19, 0.15, 0, 0.13, 0.006, 0.34),
              (0.32, 0.13, 0, 0.12, 0.007, 0.34))
    rates = {metric: recency(minutes, rows, metric, prior, weight)
             for metric, prior in zip(METRICS, priors[pos])}
    eligible = [(r, w) for r, w, m in zip(rows, weight, minutes)
                if m >= 60 and r.get("defensive_contribution") is not None]
    threshold = 10 if pos == 1 else 12
    rates["defcon"] = ((0.24 if pos == 1 else 0.08) * 5
                       + sum(w for r, w in eligible if number(r, "defensive_contribution") >= threshold)
                       ) / (5 + sum(w for _, w in eligible))
    return state, rates


def team_names(rows):
    mapping = {}
    for row in rows:
        name = row["team"]
        mapping.setdefault(row["fixture"], {})[row["was_home"] == "True"] = name
    return mapping


def team_goals(archives, fixtures, clubs):
    records = []
    for j, rows in enumerate(reversed(list(archives.values()))):
        names = team_names(rows)
        seen = set()
        for row in rows:
            fixture = row["fixture"]
            if fixture in seen or len(names[fixture]) < 2 or not row.get("team_h_score"):
                continue
            seen.add(fixture)
            records.append((names[fixture][True], names[fixture][False],
                            number(row, "team_h_score"), number(row, "team_a_score"), 0.36 / (j + 1)))
    for fix in fixtures:
        if fix["finished"] and fix["team_h_score"] is not None:
            records.append((clubs[fix["team_h"]], clubs[fix["team_a"]],
                            fix["team_h_score"], fix["team_a_score"], 1))
    weighted = lambda i: sum(r[i] * r[4] for r in records)
    weight = max(0.01, sum(r[4] for r in records))
    base = [weighted(i) / weight for i in (2, 3)] if records else [1.55, 1.23]

    def intensity(home, away):
        result = []
        for team, opponent, venue, average in ((home, away, 0, base[0]), (away, home, 1, base[1])):
            attack = [(r[2 + venue], r[4]) for r in records if normal(r[venue]) == normal(team)]
            defend = [(r[2 + venue], r[4]) for r in records if normal(r[1 - venue]) == normal(opponent)]
            atk, dfn = ((average * 8 + sum(v * w for v, w in xs)) / (8 + sum(w for _, w in xs))
                        for xs in (attack, defend))
            result.append(float(np.clip(atk * dfn / max(average, 0.1), 0.20, 4.5)))
        return result
    return intensity


def allocate(rng, weights, total):
    """Sample one index per goal with optional probability of an unassigned action."""
    size, count = weights.shape
    results = np.zeros((size, count), dtype=np.int16)
    rows = np.arange(size)
    for goal in range(int(total.max())):
        eligible = total > goal
        cumulative = weights.cumsum(axis=1)
        draw = rng.random(size) * np.maximum(1, cumulative[:, -1])
        index = (draw[:, None] >= cumulative).sum(axis=1)
        valid = eligible & (index < count)
        results[rows[valid], index[valid]] += 1
        yield valid, index, results


def simulate_fixture(rng, fix, players, profiles, rates, points, minutes, index, market_players, groups=()):
    goals = [rng.poisson(rate, size=points.shape[0]) for rate in rates]
    for side, team in enumerate((fix["team_h"], fix["team_a"])):
        club = [p for p in players if p["team"] == team]
        if not club:
            continue
        ids = [index[p["id"]] for p in club]
        pos = np.asarray([p["element_type"] - 1 for p in club])
        states, profiles_rates = zip(*(profiles[p["id"]] for p in club))
        shape = (points.shape[0], len(club))
        draws = rng.random(shape)
        start = draws < np.array([s["p_start"] for s in states])
        sub = (~start) & (draws < np.array([s["p_start"] + s["p_sub"] for s in states]))
        rotation(rng, [p["id"] for p in club], states, start, sub, groups)
        ms = np.where(start, np.clip(rng.normal([s["start_minutes"] for s in states], 10, shape), 1, 90),
                      np.where(sub, np.clip(rng.normal([s["sub_minutes"] for s in states], 9, shape), 1, 59), 0))
        ms = np.rint(ms)
        exposure = ms / 90
        metric = lambda k: np.asarray([r[k] for r in profiles_rates])
        gw_goals = np.zeros(shape, dtype=np.int16)
        assists = np.zeros(shape, dtype=np.int16)
        xg = metric("expected_goals")
        for i, player in enumerate(club):
            observed = market_players.get(player["id"])
            if observed:
                hazard, weight = observed
                state = states[i]
                playing = state["p_start"] + state["p_sub"]
                if playing > 0.05:
                    mean_minutes = (state["p_start"] * state["start_minutes"]
                                    + state["p_sub"] * state["sub_minutes"]) / playing
                    market_xg = np.clip(hazard * 90 / max(25, mean_minutes), 0.01, 1.6)
                    xg[i] = (1 - weight) * xg[i] + weight * market_xg
        shot = exposure * xg
        shot = 0.95 * shot / np.maximum(0.65, shot.sum(axis=1, keepdims=True))
        xa = exposure * metric("expected_assists")
        for goal_number, (valid, scorer, gw_goals) in enumerate(allocate(rng, shot, goals[side])):
            weights = xa.copy()
            rows = np.arange(shape[0])
            weights[rows[valid], scorer[valid]] = 0
            weights = 0.77 * weights / np.maximum(0.37, weights.sum(axis=1, keepdims=True))
            choices = (rng.random(shape[0])[:, None] >= weights.cumsum(axis=1)).sum(axis=1)
            can_assist = (goals[side] > goal_number) & (choices < len(club))
            assists[rows[can_assist], choices[can_assist]] += 1
        conceded = rng.binomial(goals[1 - side][:, None], exposure)
        scored = ((ms > 0).astype(int) + (ms >= 60)
                  + gw_goals * np.asarray(GOAL)[pos] + assists * 3
                  + ((ms >= 60) & (conceded == 0)) * np.asarray(CLEAN)[pos])
        scored += (pos == 0) * (rng.poisson(exposure * metric("saves")) // 3)
        scored -= (pos <= 1) * (conceded // 2)
        scored -= rng.random(shape) < np.minimum(1, exposure * metric("yellow_cards"))
        scored -= 3 * (rng.random(shape) < np.minimum(1, exposure * metric("red_cards")))
        dc = metric("defcon") * np.minimum(1, (ms / 75) ** 3)
        scored += 2 * ((pos != 0) & (rng.random(shape) < dc))
        bonus = np.minimum(0.95, exposure * metric("bonus") / 1.7 + 0.13 * (gw_goals + assists))
        scored += (rng.random(shape) < bonus) * rng.choice([1, 2, 3], shape, p=[0.5, 0.3, 0.2])
        points[:, ids] += scored
        # Retain max minutes so P(60+) means reaching the threshold in a single match.
        minutes[:, ids] = np.maximum(minutes[:, ids], ms)


def summary(values):
    return dict(xpts=round(float(values.mean()), 2),
                p10=round(float((values >= 10).mean()), 4),
                p6=round(float((values >= 6).mean()), 4),
                quantiles=np.quantile(values, [0.1, 0.5, 0.9]).tolist())


def lineup(roster, points, minutes, pos):
    mean = points.mean(axis=0)
    by_pos = [sorted((i for i in roster if pos[i] == p), key=lambda i: -mean[i])
              for p in range(4)]
    candidates = []
    for defenders in range(3, 6):
        for mids in range(2, 6):
            fwds = 10 - defenders - mids
            if not 1 <= fwds <= 3:
                continue
            starters = by_pos[0][:1] + by_pos[1][:defenders] + by_pos[2][:mids] + by_pos[3][:fwds]
            bench = sorted(set(roster) - set(starters) - {by_pos[0][1]}, key=lambda i: -mean[i])
            candidates.append((starters, bench, by_pos[0][1]))
    played = minutes > 0
    sims = len(points)
    best = None
    for starters, bench, reserve in candidates:
        on = played[:, starters]
        values = points[:, starters].sum(axis=1)
        values += (~on[:, 0]) * points[:, reserve]
        # Each early bench player replaces an absent starter only if a legal
        # nominal formation is still possible. Match by position where needed.
        missing = np.column_stack([((~on) & (pos[starters] == p)).sum(axis=1)
                                   for p in range(4)])
        nominal = Counter(pos[starters])
        counts = np.broadcast_to([nominal[p] for p in range(4)], (sims, 4)).copy()
        for b in bench:
            p = pos[b]
            candidates_by_pos = [p] + [q for q in range(1, 4) if q != p]
            unused = played[:, b].copy()
            for q in candidates_by_pos:
                legal = missing[:, q] > 0
                if p != q:
                    legal &= (counts[:, q] > MINIMUM[q]) & (counts[:, p] < MAXIMUM[p])
                swap = unused & legal
                missing[swap, q] -= 1
                counts[swap, q] -= 1
                counts[swap, p] += 1
                values += swap * points[:, b]
                unused &= ~swap
        pairs = [(float(np.mean(points[:, c] + (~played[:, c]) * points[:, v])), c, v)
                 for c in starters for v in starters if c != v]
        _, captain, vice = max(pairs)
        extra = points[:, captain] + (~played[:, captain]) * points[:, vice]
        final = values + extra
        boost = points[:, bench + [reserve]].sum(axis=1) + points[:, starters].sum(axis=1) - values
        data = dict(starters=starters, bench=bench, reserve=reserve, captain=captain,
                    vice=vice, score=summary(final),
                    bench_boost_gain=round(float(boost.mean()), 2),
                    triple_captain_gain=round(float(extra.mean()), 2))
        if best is None or final.mean() > best[0].mean():
            best = final, data
    return best


def solve(players, means, pos, eligible, prior, prices, budget, moves, locked=()):
    """Find a shortlist plan with a mixed-integer surrogate objective."""
    n = len(players)
    club = np.asarray([p["team"] for p in players])
    costs = np.asarray([p["now_cost"] for p in players])
    owned = np.zeros(n)
    owned[prior] = 1
    costs[prior] = prices
    decay = 0.84 ** np.arange(len(means))
    start_value = means[0] * 0.55 + (means * decay[:, None]).sum(axis=0) * 0.45
    depth_value = (means * decay[:, None]).sum(axis=0) * 0.13
    objective = -np.r_[depth_value, start_value]
    rows, lower, upper = [], [], []

    def constraint(a, b, lo=-np.inf, hi=np.inf):
        rows.append(np.r_[a, b])
        lower.append(lo)
        upper.append(hi)

    zeros = np.zeros(n)
    for p in range(4):
        mask = (pos == p).astype(float)
        constraint(mask, zeros, QUOTAS[p], QUOTAS[p])
        constraint(zeros, mask, MINIMUM[p], MAXIMUM[p])
    for t in np.unique(club):
        constraint(club == t, zeros, hi=3)
    constraint(zeros, np.ones(n), 11, 11)
    constraint(costs, zeros, hi=budget)
    if moves is not None:
        constraint(owned, zeros, 15 - moves, 15 - moves)
    matrix = np.vstack([np.asarray(rows), np.c_[-np.eye(n), np.eye(n)]])
    lb, ub = np.r_[lower, np.full(n, -np.inf)], np.r_[upper, zeros]
    minimum = np.zeros(2 * n)
    minimum[list(locked)] = 1
    result = milp(objective, integrality=np.ones(2 * n),
                  bounds=Bounds(minimum, np.r_[eligible, eligible]),
                  constraints=LinearConstraint(matrix, lb, ub),
                  options={"time_limit": 8.0, "mip_rel_gap": 0.003})
    if result.x is None:
        return None
    roster = np.flatnonzero(result.x[:n] > 0.5).tolist()
    if len(roster) != 15 or sum(costs[roster]) > budget:
        return None
    return roster


def plans(squads, players, points, minutes, args, warnings):
    ids = [p["id"] for p in players]
    index = {p: i for i, p in enumerate(ids)}
    pos = np.asarray([p["element_type"] - 1 for p in players])
    ranked_means = np.asarray([p.mean(axis=0) for p in points])
    eligible = np.asarray([bool(p.get("can_transact", not p.get("removed"))) for p in players])
    output = {}
    for name, team in squads.items():
        try:
            owned = [index[i] for i in team["ids"]]
            if len(set(owned)) != 15 or tuple(np.bincount(pos[owned], minlength=4)) != QUOTAS:
                raise ValueError("Expected 15 distinct IDs with 2 GK, 5 DEF, 5 MID and 3 FWD")
        except (KeyError, ValueError) as error:
            warnings.append(f"{name}: {error}")
            continue
        price_map = team.get("sale_prices", {})
        locked = [i for i in owned if str(ids[i]) not in price_map]
        known_budget = team.get("bank") is not None and len(locked) < len(owned)
        ft = team.get("free_transfers")
        possibilities = [("roll", owned, 0)]
        if known_budget and (ft is not None or args.wildcard or args.free_hit):
            costs = [int(price_map.get(str(ids[i]), 0)) for i in owned]
            if locked:
                warnings.append(f"{name}: players without a selling price were held fixed")
            budget = int(team["bank"]) + sum(costs)
            per_team_eligible = eligible.copy()
            per_team_eligible[owned] = True
            candidates = []
            if args.wildcard or args.free_hit:
                if locked:
                    warnings.append(f"{name}: full chip draft requires all selling prices")
                else:
                    candidates.append((None, "free_hit" if args.free_hit else "wildcard"))
            if ft is not None:
                candidates.extend((k, f"{k}_transfer") for k in range(1, min(6, max(2, ft + 1), len(owned) - len(locked)) + 1))
            for k, label in candidates:
                focus = ranked_means[:1] if label == "free_hit" else ranked_means
                roster = solve(players, focus, pos, per_team_eligible, owned, costs, budget, k, locked)
                if roster is not None:
                    possibilities.append((label, roster, 4 * max(0, k - ft) if k else 0))
        else:
            warnings.append(f"{name}: transfer plans require bank, remaining free transfers and at least one selling price")
        result = []
        baseline = None
        baseline_sim = None
        for label, roster, hit in possibilities:
            gameweeks = [lineup(roster if label != "free_hit" or j == 0 else owned, p, m, pos)
                         for j, (p, m) in enumerate(zip(points, minutes))]
            totals = [sim.mean() for sim, _ in gameweeks]
            if baseline is None:
                baseline, baseline_sim = totals, gameweeks[0][0]
            delta = gameweeks[0][0] - baseline_sim - hit
            future = sum(0.84 ** j * (xp - ref) for j, (xp, ref) in enumerate(zip(totals, baseline))) - hit
            data = gameweeks[0][1]
            for key in ("starters", "bench"):
                data[key] = [ids[i] for i in data[key]]
            for key in ("reserve", "captain", "vice"):
                data[key] = ids[data[key]]
            data.update(plan=label, hit=hit, gross_xpts_by_gw=[round(float(t), 2) for t in totals],
                        net_gain_this_gw=round(float(delta.mean()), 2),
                        probability_beats_roll_this_gw=round(float((delta > 0).mean()), 4),
                        discounted_net_gain=round(float(future), 2),
                        out=[ids[i] for i in owned if i not in roster],
                        in_=[ids[i] for i in roster if i not in owned])
            result.append(data)
        output[name] = sorted(result, key=lambda item: -item["discounted_net_gain"])
    return output


def backtest_history(archives):
    result = {}
    past_scores = defaultdict(list)
    past_positions = defaultdict(lambda: np.zeros(4))
    for season, rows in archives.items():
        gameweeks = defaultdict(lambda: defaultdict(list))
        for row in rows:
            pos = row["position"]
            if pos in POSITIONS:
                gameweeks[int(row["GW"])][(normal(row["name"]), pos)].append(row)
        errors, baseline, brier, base_brier, minute_brier = [], [], [], [], []
        for week in sorted(gameweeks):
            pending = []
            for (name, pos), fixtures in gameweeks[week].items():
                score = sum(number(r, "total_points") for r in fixtures)
                mins60 = any(number(r, "minutes") >= 60 for r in fixtures)
                prior = past_positions[pos]
                history = past_scores[(name, pos)][-9:]
                # The historical archive has no full timestamped pre-deadline
                # registration, schedule or injury snapshots. Score observed
                # returners only; this benchmark is not the full forecast model.
                if prior[0] and len(history) >= 3:
                    mean, p6, p60 = prior[1:] / prior[0]
                    w = np.exp(np.linspace(-1, 0, len(history)))
                    blend = lambda values, p: (np.dot(w, values) + 3 * p) / (w.sum() + 3)
                    pred = blend([p for p, _ in history], mean)
                    errors.append(abs(pred - score))
                    baseline.append(abs(mean - score))
                    brier.append((blend([p >= 6 for p, _ in history], p6) - (score >= 6)) ** 2)
                    base_brier.append((p6 - (score >= 6)) ** 2)
                    minute_brier.append((blend([m for _, m in history], p60) - mins60) ** 2)
                pending.append(((name, pos), (score, mins60)))
            for key, outcome in pending:
                past_scores[key].append(outcome)
                score, mins60 = outcome
                past_positions[key[1]] += (1, score, score >= 6, mins60)
        fmt = lambda values: round(float(np.mean(values)), 4) if values else None
        result[season] = dict(rounds=len(gameweeks), observations=len(errors),
                              mae=fmt(errors), position_baseline_mae=fmt(baseline),
                              brier_6_plus=fmt(brier), position_baseline_brier_6_plus=fmt(base_brier),
                              brier_60_minutes=fmt(minute_brier))
    return result


def forecast(args, boot, fixtures, archives, warnings):
    now = datetime.now(timezone.utc)
    events = boot["events"]
    parse = datetime.fromisoformat
    actionable = [e for e in events if parse(e["deadline_time"]) > now]
    if not actionable:
        raise ValueError("There is no upcoming deadline in the current FPL season")
    requested = args.gw or actionable[0]["id"]
    event = next((e for e in actionable if e["id"] == requested), None)
    if event is None:
        event = actionable[0]
        warnings.append(f"GW {requested} unavailable or locked; showing GW {event['id']}")
    weeks = [e for e in actionable if e["id"] >= event["id"]][:args.horizon]
    settled = [e["id"] for e in events if e["finished"] and e["id"] < event["id"]]
    clubs = {c["id"]: c["name"] for c in boot["teams"]}
    players = [p for p in boot["elements"] if 1 <= p["element_type"] <= 4]
    index = {p["id"]: i for i, p in enumerate(players)}
    historical = history_by_player(archives)
    history = defaultdict(list)
    with ThreadPoolExecutor(max_workers=6) as pool:
        tasks = {gw: pool.submit(live, f"event/{gw}/live/") for gw in settled}
        used = []
        for gw, task in tasks.items():
            try:
                payload = task.result()
            except (OSError, ValueError) as error:
                warnings.append(f"Skipped live history GW {gw}: {error}")
                continue
            used.append(gw)
            for elem in payload["elements"]:
                player_id = elem["id"]
                if player_id in index:
                    history[player_id].append(elem["stats"])
    if len(used) < len(settled):
        warnings.append("Incomplete current-season history")
    ratings = team_goals(archives, fixtures, clubs)
    overrides = json.loads(Path(args.overrides).read_text()) if args.overrides else {}
    market_data = json.loads(Path(args.market).read_text()) if args.market else {}
    market_details = {}
    rng = np.random.default_rng(args.seed)
    points, minutes = [], []
    for step, week in enumerate(weeks):
        round_points = np.zeros((args.draws, len(players)), dtype=np.int16)
        round_minutes = np.zeros_like(round_points)
        for fixture in fixtures:
            if fixture["event"] != week["id"]:
                continue
            teams = (fixture["team_h"], fixture["team_a"])
            club_players = [p for p in players if p["team"] in teams and not p.get("removed")]
            profiles = {}
            for p in club_players:
                player_override = overrides.get(str(p["id"]), {})
                changes = player_override.copy() if step == 0 else {}
                changes.update(player_override.get("gameweeks", {}).get(str(week["id"]), {}))
                changes.update(player_override.get("fixtures", {}).get(str(fixture["id"]), {}))
                profiles[p["id"]] = profile(p, history[p["id"]], historical,
                                            week["id"] == actionable[0]["id"], changes)
            rates = ratings(*(clubs[t] for t in teams))
            market_players = {}
            quotes = market_data.get(str(fixture["id"]), [])
            if quotes:
                rates, market_players, metadata = incorporate(rates, quotes, parse(week["deadline_time"]), now)
                market_details[fixture["id"]] = metadata
            groups = overrides.get("rotation_groups", {}).get(str(fixture["id"]), [])
            members = [i for group in groups for i in group]
            if len(members) != len(set(members)) or not set(members) <= set(profiles):
                raise ValueError("Check rotation group overlap and fixture player IDs")
            simulate_fixture(rng, fixture, club_players, profiles, rates,
                             round_points, round_minutes, index, market_players, groups)
        points.append(round_points)
        minutes.append(round_minutes)
    coverage = {label: max((int(row["GW"]) for row in rows), default=0) for label, rows in archives.items()}
    for label, rounds in coverage.items():
        if rounds < 38:
            warnings.append(f"{label} archive ends at GW {rounds}")
    squads = json.loads(Path(args.squad).read_text()) if args.squad else {}
    if "ids" in squads:
        squads = {"Account 1": squads}
    output_plans = plans(squads, players, points, minutes, args, warnings)
    if args.wildcard and not squads:
        pos = np.asarray([p["element_type"] - 1 for p in players])
        means = np.asarray([p.mean(axis=0) for p in points])
        eligible = np.asarray([bool(p.get("can_transact", not p.get("removed"))) for p in players])
        roster = solve(players, means, pos, eligible, [], [], args.budget, None)
        if roster is not None:
            _, draft = lineup(roster, points[0], minutes[0], pos)
            for key in ("starters", "bench"):
                draft[key] = [players[i]["id"] for i in draft[key]]
            for key in ("reserve", "captain", "vice"):
                draft[key] = players[draft[key]]["id"]
            output_plans["Draft"] = [draft]
    week_ids = [e["id"] for e in weeks]
    means = np.array([pts.mean(axis=0) for pts in points])
    paths = {name: route(team, players, means, week_ids) for name, team in squads.items()
             if name in output_plans and not args.free_hit and not args.wildcard}
    chip_timing = {name: compare_weeks(team, players, points, minutes, week_ids, boot["chips"], solve, lineup)
                  for name, team in squads.items() if args.chip_timing and name in output_plans}
    independent = challenger(archives, history, players)
    fixture_counts = Counter(t for fix in fixtures if fix["event"] == week_ids[0]
                             for t in (fix["team_h"], fix["team_a"]))
    results = []
    for i, p in enumerate(players):
        entries = []
        for week, sims, ms in zip(weeks, points, minutes):
            entries.append(dict(gw=week["id"], **summary(sims[:, i]),
                                p60=round(float((ms[:, i] >= 60).mean()), 4),
                                p_appearance=round(float((ms[:, i] > 0).mean()), 4)))
        name = p["first_name"] + " " + p["second_name"]
        results.append(dict(id=p["id"], player=name, web_name=p["web_name"],
                            team=clubs[p["team"]], pos=POSITIONS[p["element_type"] - 1],
                            price=p["now_cost"], ownership=p["selected_by_percent"],
                            challenger_xpts=round(independent[p["id"]]*fixture_counts[p["team"]],2) if independent else None,
                            status=p["status"], news=p["news"],
                            selectable=bool(p.get("can_transact", not p.get("removed"))),
                            gameweeks=entries))
    results.sort(key=lambda result: -result["gameweeks"][0]["xpts"])
    return dict(season=boot["events"][0]["deadline_time"][:4],
                deadline_utc=event["deadline_time"], as_of_utc=now.isoformat(),
                rounds=[e["id"] for e in weeks], archive_final_gw=coverage,
                live_history_rounds=used, simulations=args.draws,
                chip_timing=chip_timing, transfer_paths=paths, accounts=output_plans, players=results, market=market_details)


def score_snapshot(snapshot, boot):
    """Compare a timestamped deadline forecast with official FPL results."""
    parse = datetime.fromisoformat
    if snapshot["season"] != boot["events"][0]["deadline_time"][:4]:
        raise ValueError("The snapshot belongs to a different FPL season")
    gw = snapshot["rounds"][0]
    event = next(e for e in boot["events"] if e["id"] == gw)
    deadline = parse(event["deadline_time"])
    if parse(snapshot["as_of_utc"]) >= min(deadline, parse(snapshot["deadline_utc"])):
        raise ValueError("A pre-deadline forecast snapshot is required")
    if not event["finished"]:
        raise ValueError(f"Official results for GW {gw} are still provisional")
    official = {p["id"]: p for p in live(f"event/{gw}/live/")["elements"]}
    forecast_rows = [p for p in snapshot["players"] if p["selectable"] and p["id"] in official]
    if not forecast_rows:
        raise ValueError("The snapshot has no selectable players matching official results")
    pred = [p["gameweeks"][0] for p in forecast_rows]
    actual = np.array([official[p["id"]]["stats"]["total_points"] for p in forecast_rows])
    probs = np.array([r["p6"] for r in pred])
    quantiles = np.array([r["quantiles"] for r in pred])
    reliability = []
    for lo, hi in zip([0, 0.10, 0.25, 0.50, 0.75], [0.10, 0.25, 0.50, 0.75, 1.01]):
        mask = (probs >= lo) & (probs < hi)
        if mask.any():
            reliability.append(dict(count=int(mask.sum()), predicted=round(float(probs[mask].mean()), 4),
                                    observed=round(float((actual[mask] >= 6).mean()), 4)))
    # Score the same single-fixture threshold as the forecast, including doubles.
    sixty = []
    for row, forecast_row in zip(forecast_rows, pred):
        appearance = official[row["id"]]
        match_minutes = [stat["value"] for fixture in appearance["explain"]
                         for stat in fixture["stats"] if stat["identifier"] == "minutes"]
        sixty.append((forecast_row["p60"], max(match_minutes, default=0) >= 60))
    calibration = []
    for low in range(0, 100, 10):
        bucket = [(p,y) for p,y in sixty if low/100 <= p < (low+10)/100 or (low==90 and p==1)]
        if bucket:
            calibration.append(dict(min_percent=low, n=len(bucket),
                                    predicted=float(np.mean([p for p,y in bucket])),
                                    observed=float(np.mean([y for p,y in bucket]))))
    paired = [(row["challenger_xpts"], pred[i]["xpts"], actual[i])
              for i,row in enumerate(forecast_rows) if row.get("challenger_xpts") is not None]
    comparison = {}
    if paired:
        other, primary, outcome = np.asarray(paired).T
        comparison = dict(n=len(paired), simulation_mae=float(np.abs(primary-outcome).mean()),
                          challenger_mae=float(np.abs(other-outcome).mean()))
    return dict(gw=gw, evaluated_players=len(actual), model_comparison=comparison, reliability_60_minutes=calibration,
                mae=round(float(np.abs(actual - [r["xpts"] for r in pred]).mean()), 4),
                brier_6_plus=round(float(np.square((actual >= 6) - probs).mean()), 4),
                coverage_p10_to_p90=round(float(((actual >= quantiles[:, 0])
                                                 & (actual <= quantiles[:, 2])).mean()), 4),
                reliability_6_plus=reliability)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["forecast", "backtest", "score", "market-audit"])
    parser.add_argument("--chip-timing", action="store_true", help="Compare chip gains across the forecast horizon")
    parser.add_argument("--gw", type=int)
    parser.add_argument("--horizon", type=int, choices=range(1, 7), default=5)
    parser.add_argument("--draws", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=1327)
    parser.add_argument("--squad")
    parser.add_argument("--overrides")
    parser.add_argument("--market", help="JSON of timestamped markets keyed by official fixture ID")
    parser.add_argument("--output")
    parser.add_argument("--snapshot")
    parser.add_argument("--budget", type=int, default=1000)
    chips = parser.add_mutually_exclusive_group()
    chips.add_argument("--wildcard", action="store_true")
    chips.add_argument("--free-hit", action="store_true")
    args = parser.parse_args()
    if args.draws < 100:
        parser.error("--draws must be at least 100")
    warnings = []
    if args.command == "market-audit":
        if not args.market:
            parser.error("market-audit requires --market with historical cases")
        result = {"historical_markets": audit(json.loads(Path(args.market).read_text()))}
    else:
        boot = live("bootstrap-static/")
        year = datetime.fromisoformat(boot["events"][0]["deadline_time"]).year
        if args.command == "score":
            if not args.snapshot:
                parser.error("score requires --snapshot from a pre-deadline forecast")
            result = score_snapshot(json.loads(Path(args.snapshot).read_text()), boot)
        else:
            archives = historical_rows(year, warnings)
            if args.command == "backtest":
                result = {"historical_benchmark": backtest_history(archives)}
            else:
                result = forecast(args, boot, live("fixtures/"), archives, warnings)
    result["warnings"] = warnings
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()
