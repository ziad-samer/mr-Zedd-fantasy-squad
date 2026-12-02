"""Scenario tools for pre-deadline planning."""
from collections import Counter, defaultdict
from itertools import combinations
import numpy as np


def rotation(rng, club_ids, states, start, sub, groups):
    for group in groups:
        members = [club_ids.index(i) for i in group if i in club_ids]
        if not members:
            continue
        if len(members) != len(group) or len(set(group)) != len(group):
            raise ValueError("A rotation group must contain distinct active teammates")
        weights = np.array([states[i]["p_start"] for i in members])
        weights /= max(1., weights.sum())
        selections = np.searchsorted(weights.cumsum(), rng.random(len(start)))
        for j, i in enumerate(members):
            start[:, i] = selections == j
            conditional = states[i]["p_sub"] / max(0.001, 1 - states[i]["p_start"])
            sub[:, i] = ~start[:, i] & (rng.random(len(start)) < min(1, conditional))


def features(rows, pos):
    recent = rows[-6:]
    values = [[float(r.get(k) or 0) for k in ("minutes", "total_points", "expected_goals", "expected_assists")] for r in recent]
    avg = np.mean(values, axis=0) if values else np.zeros(4)
    return [1, *(np.eye(4)[pos]), avg[0]/90, avg[1], avg[2], avg[3], len(recent)/6]


def challenger(archives, history, players):
    design, target = [], []
    for rows in archives.values():
        histories = defaultdict(list)
        weeks = defaultdict(list)
        for r in rows:
            weeks[int(r["GW"])].append(r)
        for gw in sorted(weeks):
            for r in weeks[gw]:
                if r["position"] not in ("GK","DEF","MID","FWD"):
                    continue
                pos = ("GK","DEF","MID","FWD").index(r["position"])
                design.append(features(histories[r["element"]], pos))
                target.append(float(r["total_points"]))
            for r in weeks[gw]:
                histories[r["element"]].append(r)
    if not design:
        return {}
    x = np.asarray(design)
    coeff = np.linalg.solve(x.T @ x + 8*np.eye(x.shape[1]), x.T @ target)
    return {p["id"]: max(0., float(np.dot(coeff, features(history[p["id"]], p["element_type"]-1)))) for p in players}


def route(team, players, means, weeks):
    """Beam search over weekly holds, singles and funded pairs at fixed prices."""
    lookup = {p["id"]: i for i,p in enumerate(players)}
    roster = tuple(sorted(lookup[i] for i in team["ids"]))
    sale = {lookup[int(i)]: int(v) for i,v in team.get("sale_prices",{}).items() if int(i) in lookup}
    if team.get("bank") is None or team.get("free_transfers") is None or not sale:
        return None
    prices = [p["now_cost"] for p in players]
    pos = [p["element_type"] for p in players]
    clubs = [p["team"] for p in players]
    pool = [i for i,p in enumerate(players) if p.get("can_transact",True) and not p.get("removed")]
    def value(squad, xp):
        groups = [sorted((xp[i] for i in squad if pos[i]==p), reverse=True) for p in range(1,5)]
        compulsory = [1,3,2,1]
        mandatory = sum(sum(g[:k]) for g,k in zip(groups,compulsory))
        flex = sorted((v for g,k in zip(groups[1:],compulsory[1:]) for v in g[k:]),reverse=True)
        return mandatory + sum(flex[:4]) + max(g[0] for g in groups)
    # Each state carries actual sale values of original players still owned.
    states = [(0., roster, team["bank"], team["free_transfers"], frozenset(roster), [])]
    for w,gw in enumerate(weeks):
        xp = means[w]
        outlook = np.average(means[w:],axis=0,weights=0.84**np.arange(len(means)-w))
        candidates = {}
        for score, squad, bank, ft, originals, path in states:
            moves = []
            for a in squad:
                if a in originals and a not in sale:
                    continue
                sell = sale[a] if a in originals else prices[a]
                options = [b for b in pool if pos[b]==pos[a] and b not in squad]
                # Include cheap enablers as well as high projected points.
                options = sorted(options,key=lambda b:-outlook[b])[:8] + sorted(options,key=lambda b:(prices[b],-outlook[b]))[:4]
                moves.extend((a,b,sell-prices[b]) for b in set(options))
            ranked = sorted(moves,key=lambda m: outlook[m[1]]-outlook[m[0]],reverse=True)
            paired = list(dict.fromkeys(ranked[:14]+sorted(moves,key=lambda m:-m[2])[:8]))
            options = [()] + [(m,) for m in moves] + list(combinations(paired,2))
            for swaps in options:
                outs={m[0] for m in swaps}
                ins={m[1] for m in swaps}
                cash=bank+sum(m[2] for m in swaps)
                if cash<0 or len(outs)!=len(swaps) or len(ins)!=len(swaps):
                    continue
                new=tuple(sorted(set(squad)-outs|ins))
                if swaps and max(Counter(clubs[i] for i in new).values())>3:
                    continue
                hit=4*max(0,len(swaps)-ft)
                remaining=min(5,max(0,ft-len(swaps))+1)
                total=score+0.84**w*(value(new,xp)-hit)
                key=(new,cash,remaining,originals-outs)
                step=dict(gw=gw,bank=cash,ft_before=ft,ft_next=remaining,hit=hit,
                          transfers=[[players[a]["id"],players[b]["id"]] for a,b,_ in swaps])
                saved=candidates.get(key)
                if saved is None or total>saved[0]:
                    candidates[key]=(total,new,cash,remaining,originals-outs,path+[step])
        # Preserve both the wait-first and move-first alternatives through pruning.
        states=[]
        for wait in (False,True):
            subset=[s for s in candidates.values() if bool(s[-1][0]["transfers"]) != wait]
            states.extend(sorted(subset,key=lambda s:-(s[0]+0.45*s[3]))[:8])
    best={}
    for s in states:
        label="move_first" if s[-1][0]["transfers"] else "wait_first"
        if label not in best or s[0]>best[label]["objective"]:
            best[label]=dict(objective=float(s[0]),weeks=s[-1])
    return best
