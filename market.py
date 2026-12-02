"""Convert timestamped pre-deadline market observations to football goal rates."""

from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np
from scipy.optimize import least_squares
from scipy.stats import poisson, skellam

MARKETS = {"result": 3, "over_2_5": 2, "home_scores": 2, "away_scores": 2}


def probabilities(odds, n):
    """Proportional margin removal on a complete mutually exclusive market."""
    array = np.asarray(odds, dtype=float)
    if array.shape != (n,) or not np.all(np.isfinite(array)) or np.any(array <= 1):
        raise ValueError(f"Expected {n} finite decimal odds above 1")
    raw = 1 / array
    if not 0.97 <= raw.sum() <= 1.25:
        raise ValueError("Inconsistent market odds or excessive overround")
    return raw / raw.sum()


def normalise_quotes(quotes, deadline, as_of):
    deadline = min(deadline, as_of)
    groups = defaultdict(list)
    flags = []
    for row in quotes:
        try:
            timestamp = datetime.fromisoformat(row["observed_at"])
            if not timestamp.tzinfo or timestamp > deadline or not row["source"] or not row["provider"]:
                raise ValueError("Quote must have a named source and a timezone-aware pre-deadline timestamp")
            if not row.get("market_key") in MARKETS and row.get("market_key") != "player_scores":
                raise ValueError("Unsupported market")
            key = row["market_key"]
            if key == "player_scores":
                if row.get("settlement") != "any_appearance":
                    raise ValueError("Player yes/no requires matching settlement conditional on any appearance")
                key = f"player:{int(row['player_id'])}"
            n = MARKETS.get(key, 2)
            probs = probabilities(row["odds"], n)
            groups[key, row["provider"].casefold().strip()].append((timestamp, probs))
        except (ValueError, KeyError, TypeError) as error:
            flags.append(str(error))
    consensus = defaultdict(list)
    moves = defaultdict(list)
    for (key, provider), prices in groups.items():
        prices.sort(key=lambda value: value[0])
        timestamp, latest = prices[-1]
        if deadline - timestamp > timedelta(hours=36):
            continue
        consensus[key].append(latest)
        window = [prob for time, prob in prices[:-1] if timestamp - time >= timedelta(minutes=60)
                  and deadline - time <= timedelta(hours=48)]
        if window:
            moves[key].append(latest - window[0])
    return consensus, moves, flags


def indicators(rates):
    home, away = rates
    return {"result": np.asarray([skellam.sf(0, home, away), skellam.pmf(0, home, away),
                                  skellam.cdf(-1, home, away)]),
            "over_2_5": np.asarray([poisson.sf(2, home + away)]),
            "home_scores": np.asarray([-np.expm1(-home)]),
            "away_scores": np.asarray([-np.expm1(-away)])}


def incorporate(base_rates, quotes, deadline, as_of):
    consensus, moves, flags = normalise_quotes(quotes, deadline, as_of)
    targets = {}
    for key in MARKETS.keys() & consensus.keys():
        median = np.median(consensus[key], axis=0)
        targets[key] = median / median.sum() if key == "result" else median[:1]
    baseline = np.asarray(base_rates)
    fit = baseline
    weight = 0.0
    if targets:
        def residual(rates):
            estimate = indicators(rates)
            observed = [estimate[key] - targets[key] for key in sorted(targets)]
            # Anchor the estimate to identify underdetermined markets such
            # as a totals-only quote and regularise mismatched Poisson prices.
            return np.concatenate([*observed, 0.13 * (np.log(rates) - np.log(baseline))])

        solution = least_squares(residual, baseline, bounds=(0.12, 5.5))
        fit = solution.x
        depth = max(len(consensus[k]) for k in targets)
        maximum = 0.25 if depth >= 2 else 0.12
        weight = min(maximum, 0.12) if len(targets) == 1 else maximum
    blended = np.exp((1 - weight) * np.log(baseline) + weight * np.log(fit))
    player_hazards = {}
    for key, group in consensus.items():
        if key.startswith("player:"):
            fair = np.clip(np.median(group, axis=0)[0], 0.001, 0.98)
            player_hazards[int(key.split(":")[1])] = (float(-np.log1p(-fair)), 0.20 if len(group) >= 2 else 0.09)

    def confirmed_movement(changes):
        if len(changes) < 2:
            return None
        array = np.asarray(changes)
        improving = (array >= 0.025).sum(axis=0) >= 2
        falling = (array <= -0.025).sum(axis=0) >= 2
        if not np.any(improving | falling):
            return None
        return np.where(improving | falling, np.median(array, axis=0), 0).round(3).tolist()

    metadata = dict(weight=weight, independent_provider_counts={k: len(v) for k, v in consensus.items()},
                    market_goal_rates=np.round(fit, 3).tolist(), blended_goal_rates=np.round(blended, 3).tolist(),
                    moves={k: shift for k, changes in moves.items()
                           if (shift := confirmed_movement(changes)) is not None},
                    warnings=flags)
    return blended, player_hazards, metadata


def audit(cases):
    """Evaluate complete, historical early/late quotes against settled events."""
    observations = defaultdict(list)
    seen = set()
    for row in cases:
        key = row["market_key"]
        n = MARKETS.get(key, 2)
        if key not in MARKETS and key != "player_scores":
            raise ValueError(f"Unsupported audit market {key}")
        if key == "player_scores" and row.get("settlement") != "any_appearance":
            raise ValueError("Scorer audit requires consistent any-appearance settlement")
        provider = row["provider"].casefold().strip()
        uid = (row["event_key"], provider, key)
        if not provider or uid in seen or not row.get("source"):
            raise ValueError("Each case must identify a unique event, market, provider and source")
        seen.add(uid)
        before = datetime.fromisoformat(row["early_at"])
        after = datetime.fromisoformat(row["late_at"])
        deadline = datetime.fromisoformat(row["deadline"])
        settled = datetime.fromisoformat(row["settled_at"])
        if not all(t.tzinfo for t in (before, after, deadline, settled)) or not before < after <= deadline < settled:
            raise ValueError("Expected timestamped early < late <= FPL deadline < settlement")
        if not 18 <= (deadline - before).total_seconds() / 3600 <= 36:
            continue
        if not 0 <= (deadline - after).total_seconds() / 3600 <= 3:
            continue
        outcome = int(row["outcome_index"])
        if not 0 <= outcome < n:
            raise ValueError("Outcome is outside this market")
        early = probabilities(row["early_odds"], n)
        late = probabilities(row["late_odds"], n)
        observations[provider, key].append((deadline, settled, outcome, early, late))

    results = []
    for (provider, key), rows in sorted(observations.items()):
        weeks = len({row[0].date() for row in rows})
        rolling = []
        strengths = (0, 0.25, 0.5, 1.0)
        as_series = sorted(rows, key=lambda row: row[0])

        def project(early, late, strength):
            adj = np.log(late) + strength * np.log(late / early)
            relative = np.exp(adj - adj.max())
            return relative / relative.sum()

        for deadline, _, outcome, early, late in as_series:
            training = [(y, a, b) for _, settled, y, a, b in as_series if settled < deadline]
            if len(training) < 40:
                continue
            strength = min(strengths, key=lambda k: sum(-np.log(project(a, b, k)[y]) for y, a, b in training))
            rolling.append((deadline, outcome, early, late, project(early, late, strength)))
        output = dict(provider=provider, market=key, cases=len(rows), deadline_dates=weeks,
                      held_out_cases=len(rolling), held_out_dates=len({r[0].date() for r in rolling}))
        if rolling:
            y = np.array([row[1] for row in rolling])
            for name, offset in (("early", 2), ("late", 3), ("late_plus_move", 4)):
                predicted = np.asarray([row[offset] for row in rolling])
                one_hot = np.eye(predicted.shape[1])[y]
                output[name] = dict(
                    brier=round(float(np.square(predicted - one_hot).sum(axis=1).mean()), 5),
                    log_loss=round(float(-np.log(predicted[np.arange(len(y)), y]).mean()), 5))
        results.append(output)
    return results
