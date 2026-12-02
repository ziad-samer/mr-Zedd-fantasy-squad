# Mr Zeddd Fantasy Squad

**Should you make the transfer, or is the free transfer worth more next week?**

Give Mr Zeddd Fantasy Squad a screenshot of your Fantasy Premier League team. Get a starting XI, captain, vice-captain, bench order and transfer recommendation based on the squad you actually own. See the expected points behind a close call and the team news that could change it.

**Built for FPL managers by Ziad Samer Abbas.** Use it as a conversational agent skill or run the Python forecast engine directly.

## Install

**[Download for Claude](https://raw.githubusercontent.com/ziad-samer/mr-Zedd-fantasy-squad/main/mr-z-fantasy-squad.zip)** · **[Install in Codex](#install-in-codex)** · **[Live accuracy record](ACCURACY.md)**

In Claude, open **Customize → Skills → Create skill → Upload a skill**, upload the linked ZIP and enable it. Use an environment with Python execution, NumPy, SciPy and network access to the public data sources. Attach your Transfers screenshot and ask for your next gameweek plan.

### Install in Codex

Paste this into Codex:

> Install the skill from https://github.com/ziad-samer/mr-Zedd-fantasy-squad in this project. Extract the published mr-z-fantasy-squad.zip into .agents/skills/ so that .agents/skills/mr-z-fantasy-squad/SKILL.md exists. Install its requirements in the project Python environment and check python fpl.py --help from the skill directory.

### Which week should I use a chip?

```sh
python fpl.py forecast --squad team.json --horizon 6 --chip-timing --output plan.json
```

Read each account’s `chip_timing` table for chip, week and projected gain. Set `available_chips` on your squad with any of `free_hit`, `wildcard`, `triple_captain`, `bench_boost` (an empty list means all used). Without it, the output is conditional on ownership. The simulator holds the original squad and prices fixed for the baseline. Free Hit benefits last one week; Wildcard benefits run to the end of the horizon. The best week for each chip uses discounted gains. Compare chips independently; check conflicting weeks and chip inventory across reset windows before playing. Full sale prices and bank are required for rebuilds.

## One player, two different decisions

Imagine a midfielder you want costs **£7.0m**, and the player you would sell brings in **£5.0m**. Both managers like the same fixture. Their best options depend on what it takes to fund the move.

| | Squad A | Squad B |
|---|---|---|
| Money in the bank | £2.0m | £0.0m |
| Free transfers | 1 | 1 |
| Cost of buying now | One free transfer | A second sale releasing £2.0m and a four-point hit |
| Decision to compare | Buy now or carry the transfer | Make the funded pair now or wait for a second free transfer |

Suppose the pair of moves gains **3.0 expected points this week** before the hit. Squad B is **1.0 expected point behind holding** after the deduction. The next question is whether the advantage in later fixtures pays that point back. The planner explores both paths.

*Illustrative example with fictional prices and projections.*

## What makes a gameweek report useful?

| Decision | What you get |
|---|---|
| **Start or bench** | A legal formation, an ordered bench and a reserve goalkeeper. Simulations account for absences, automatic substitutions and vice-captain fallback. |
| **Captaincy** | Expected points, the chance of reaching 60 minutes and the chance of scoring 10+ FPL points. In a close call, compare starting, cameo and absence scenarios. |
| **Transfers** | Buy, sell or roll using your bank, actual selling prices and free transfers. Compare the cost of a hit with the projected gain this week and over the planning horizon. |
| **Rotation** | Model players competing for one starting role when team news supports it. See which decisions depend on a manager’s lineup. |
| **Chips** | Assess the extra points from Bench Boost or Triple Captain and compare a temporary Free Hit squad or permanent Wildcard draft with ordinary transfers. |
| **Multiple squads** | Analyse each manager’s budget, players and transfer allowance independently using the same fixture forecasts. |
| **Learning from results** | Save a forecast before the deadline, then score it against official results. Look at point error and how often predicted probabilities materialise. |

## Use it with a screenshot

1. Download and extract the repository. Install the Python dependencies below in the environment where your agent runs.
2. For a Codex project, copy the extracted files into **.agents/skills/mr-z-fantasy-squad/** in that project. For a user-wide install, use **~/.agents/skills/mr-z-fantasy-squad/**. Start a fresh session and invoke **$mr-z-fantasy-squad**.
3. Attach your **Transfers** screen with all 15 players, selling prices, bank and free transfers visible. Add **Pick Team** if you want the current captain, bench order and chip status checked. Label screenshots if you use two accounts.

> Use $mr-z-fantasy-squad for the next gameweek. I have two free transfers. Compare buying now with rolling, pick my captain and tell me which piece of team news could change your call.

An image-capable agent reads the screenshot. Its web access supplies press updates and public market observations. The Python engine consumes structured data and can also run on its own.

## Run a forecast in Python

From the repository root, using Python **3.12** and an internet connection:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python fpl.py forecast --horizon 5 --output forecast.json
```

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`. The first command that runs the engine downloads public fixture and player data. Open `forecast.json` for the next deadline, player projections and data-coverage warnings. To get personalised transfers, supply your 15 player IDs and sale prices using the [squad input guide](inputs.md).

```sh
python fpl.py forecast --squad team.json --output pre-deadline.json
python fpl.py score --snapshot pre-deadline.json
```

Run the second command after the gameweek finishes, during the same FPL season. To explore the available options, run the script with `--help`. Keep screenshots, squad files and forecast snapshots outside your public repository.

## Inside the forecast

The engine combines the **two previous completed seasons** with finished gameweeks from the current season. It estimates team scoring rates, player minutes and attacking involvement, then simulates fixtures and applies FPL points by position. The default run uses **5,000 draws**. A separate ridge-regression model offers a second estimate for the upcoming gameweek.

Linked transfer planning compares moving now with waiting, usually over **four to six rounds**. It searches a shortlist of affordable routes, allows up to two moves per week in that search and holds prices fixed. A fresh injury or price change can alter the best route.

Optional timestamped market odds can inform team scoring and clean-sheet estimates. Supply verified quotes via `--market` and compare the result with the football-only forecast. The tool also supports historical odds audits. [Model details](model.md) · [Market inputs and audit method](market.md)

## How to judge the numbers

**5.2 expected points** is an average across simulated outcomes. **15% chance of 10+ points** describes upside. Both can apply to the same captain. A narrow difference between players deserves a look at minutes and team news before committing a transfer.

The `backtest` command evaluates a historical rolling benchmark. The `score` command measures a real pre-deadline forecast against the finished gameweek. Use a series of saved forecasts to assess live accuracy over time. Archive coverage, uncertain selections and simplified bonus scoring all affect results.

## Data and project notes

Live fixtures, official scoring and player data come from [Fantasy Premier League](https://fantasy.premierleague.com/). Historical player-match data comes from the [community FPL archive](https://github.com/vaastav/Fantasy-Premier-League). Each data provider’s terms apply to its data. This is an independent fan project.

To report a reproducible issue, include the gameweek, command, expected result and anonymised inputs. For model suggestions, include an example where the change would have affected a pre-deadline decision.
