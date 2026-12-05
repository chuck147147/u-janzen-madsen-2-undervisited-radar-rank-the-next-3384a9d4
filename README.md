[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/chuck147147/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/chuck147147/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

# Undervisited Radar

A breakout forecaster for Roblox games. Given one snapshot of game records,
it ranks the under-25,000-visit games most likely to pass 100,000 total visits
within the next 30 days. Python 3.13, standard library only, no network, fully
deterministic.

## How it works

A game breaks out when its visits reach 100,000, so the program projects each
eligible game's total 30 days ahead and ranks by that projection:

- **Level** — median of the last 3 non-zero daily visits.
- **Trend** — Theil–Sen slope of log daily visits over the last 7 non-zero
  days (robust to single-day noise).
- **Staying power** — favorites share and average session length scale the
  effective growth rate up or down.
- **Spike rejection** — a one-day spike that jumps sharply and fades (the
  classic false positive) is projected as baseline plus a geometrically
  decaying tail, not as growth.
- **Projection** — level × Σ exp(r·t) over 30 days, daily level capped at 20×,
  with the observed slope shrunk ×0.7 and capped at 0.16/day. Only games
  projecting to ≥ 80,000 total visits are picked.
- **Week kind** — a week where nothing breaks out is slower and weaker still.
  When few games are growing at all and eligible-platform drift is low, the
  week is treated as dead: a pick then also needs a slope of at least
  0.12/day, so the answer is an empty list instead of a fading launch.
- **New launches** (fewer than 5 non-zero days) are never picked: with almost
  no history their outcome is a lottery ticket, and wrong picks cost points.

## Run

```sh
python3 main.py <snapshot.in> <answer.out>
```

With no arguments it reads the single `*.in` file under `/input` and writes
`/output/<id>.out`, as the grader mounts it. Runtime is ~0.06 s per snapshot.

## Results on the public examples

Checked with the kit checker (`node examples/reference/checker/pack/main.ts`):

| case | score | bar | result |
| ---- | ----- | --- | ------ |
| ex1 | 1.000 | 1.0 | pass |
| p01–p09 (quiet/normal/viral) | 0.454–0.867 | 0.4 | pass |
| p10–p12 (no-breakout weeks) | 1.000 (empty list) | 0.4 | pass |

13/13 public examples pass; average score 0.742. The two weakest cases are
normal weeks (p05: 0.454, p06: 0.492), where several breakouts are brand-new
launches or flat games that only start rising after the snapshot — by design
unpredictable from the snapshot, and deliberately not chased.

MIT © 2026 chuck147147.
