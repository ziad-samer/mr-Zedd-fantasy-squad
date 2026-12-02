# Sources and inputs

Primary sources: https://fantasy.premierleague.com/help/rules and official endpoints at https://fantasy.premierleague.com/api/ (bootstrap-static/, fixtures/, event/{GW}/live/, entry/{id}/history/, entry/{id}/event/{GW}/picks/). Verify current rules and deadline with The Scout on https://www.premierleague.com/ and use official club/team press conferences for late news, supported by credible UK football reporters. Use public xG sources as a cross-check, tracking provider and definition; FPL assists and conventional assists differ. Treat a public injury chance flag, a press quote and a predicted XI differently. If explicitly using public match probabilities, timestamp them, remove bookmaker margin from mutually exclusive exhaustive outcomes, and blend out-of-sample-tested data only. Never invent market prices or infer effective ownership from raw ownership.

Historical player-match data: https://github.com/vaastav/Fantasy-Premier-League/tree/master/data, fallback https://github.com/TopMarx/fpl or https://github.com/FabianMyrvang/fpl-analytics. Inspect coverage, minutes, fixture IDs, names and missing columns before substituting. The script pulls the two completed seasons relative to the FPL calendar plus settled gameweeks of the live season. If a historical season is partial, the script reports the observed last gameweek. Avoid relying on old points as contemporary rule labels, and avoid mixing matching naked player IDs across seasons. The bundled historical prior uses unique normalised names with position agreement. It can miss changed spellings and positions, and does not intentionally match ambiguous names. Prefer checked persistent IDs when building a revised data pipeline.

## JSON input

Use integers in tenths of £m for `bank`, purchase and sale data. Get current *selling* prices from Transfers. If only some selling prices are visible, include those and omit the rest. The optimiser retains players with unknown sale values. If bank or remaining free transfers is missing, offer the lineup and make any transfer conditional until confirmed. A full chip rebuild requires all selling prices. `free_transfers` should represent transfers currently remaining. Supply already committed hit points separately when discussing the user's final gameweek score. The optimizer compares only incremental transfers from the supplied current squad.

```json
{"ids":[1,2,3], "bank":15, "free_transfers":2, "sale_prices":{"1":52,"2":45}}
```

The real input needs 15 unique IDs with the official 2 GK / 5 DEF / 5 MID / 3 FWD split. For Wildcard use the squad's sale prices and bank to value allowed transfers. A new draft without an existing squad uses the verified initial budget (CLI default 1000). For Free Hit use `--free-hit` with the manager's current squad and bank, and verify chip eligibility in the account. The temporary proposal reverts in future GWs. Pass both accounts in one file as `{"Account 1": {…}, "Account 2": {…}}`; each value follows the single-account format above.

Overrides are keyed by current FPL ID, with optional `p_start` and `p_sub` (unconditional, sum at most 1), `start_minutes`, `sub_minutes`, and `note` describing timestamped evidence. Optionally set `gameweeks` with keys by GW, each containing the same probability/minutes keys. Without a GW-specific override the flat values apply to the first forecast week. In double weeks the same override is applied to both fixtures unless there is a `fixtures` mapping keyed by official fixture ID, which has highest priority. Use explicit future overrides only if evidence supports them. Pass distinct files for sensitivity runs.

```json
{"123":{"p_start":0.50,"p_sub":0.25,"note":"Example scenario only", "fixtures":{"456":{"p_start":0.70,"p_sub":0.20}}}}
```
