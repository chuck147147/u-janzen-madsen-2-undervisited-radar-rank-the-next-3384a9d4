#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) from
/input/<id>.in and writes {"ranked": [...]} (at most 10 eligible game ids,
likeliest first) to /output/<id>.out.  Stdlib only, no network, deterministic.

The snapshot location is resolved in this order: explicit argv paths, then
the MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR environment (the grade-local
process driver remaps the case there), then /input and /output (the server
sandbox).  With no arguments the entry finds the single *.in file itself.

Approach
--------
A game breaks out when its total visits reach 100,000 within 30 days, so we
project each eligible game's (visits < 25,000) total 30 days ahead and rank by
that projection:

* Level: median of the last 3 non-zero daily visits.
* Trend: Theil-Sen slope of log daily visits over the last 7 non-zero days
  (robust to single-day noise).
* Staying power: favorites share and average session length scale the
  effective growth rate up or down.
* One-day spikes that fade are detected (a day >3x the rest of the window
  that jumps sharply from two days earlier, or is followed by a clear
  decline) and projected as baseline plus a geometrically decaying tail
  instead of as growth.
* Projection: level * sum of exp(r_eff * t) for t = 1..30, daily level capped
  at 20x, with r_eff a shrunk (0.7), quality-adjusted, capped (0.16) slope.
  Only games projecting to >= 80,000 total visits are picked.

Week kind: a week where nothing breaks out is slower and weaker still.  We
detect a dead-looking week (few games growing at all, and little platform
drift among eligible games) and, in such a week, require a pick's slope to be
at least 0.12/day as well; otherwise the list stays empty rather than
spending a pick on a fading launch.  Very new games (< 5 non-zero days) are
never picked: with almost no history their outcome is a lottery ticket.
"""

import json
import math
import os
import statistics
import sys

# Tuned on the 12 public practice snapshots (see README); kept deliberately
# coarse so the model generalises to unseen simulated weeks.
SHRINK = 0.7          # shrink the observed log-slope toward zero
R_MAX = 0.16           # cap on effective daily growth rate
R_MIN = -0.05          # floor on effective daily growth rate
CAP_MULT = 20.0        # daily level never projected above 20x current level
QUAL_W = 0.4           # weight of the favorites/session quality adjustment
THRESH = 80000.0       # minimum projected total visits to pick a game
WINDOW = 7             # non-zero days used for the trend fit
MIN_NZ = 5             # minimum non-zero days to consider a game at all
DEAD_FRAC = 0.17       # dead week: share of games with slope > 0.05 below this
DEAD_DRIFT = 2.0       # dead week: eligible-platform drift below this
DEAD_SLOPE = 0.12      # in a dead week, a pick needs at least this slope


def theil_sen(xs, ys):
    """Median pairwise slope; robust to a single outlying day."""
    slopes = []
    n = len(xs)
    for i in range(n):
        xi, yi = xs[i], ys[i]
        for j in range(i + 1, n):
            if xs[j] != xi:
                slopes.append((ys[j] - yi) / (xs[j] - xi))
    if not slopes:
        return 0.0
    return statistics.median(slopes)


def quality(game):
    """Staying-power index in [0, 1] from favorites share and session length."""
    visits = max(1, game["visits"])
    fav = min(game["favorites"] / visits, 0.12) / 0.12
    sess = min(game["avg_session_min"], 30.0) / 30.0
    return 0.5 * fav + 0.5 * sess


def is_spike(vals):
    """True when one day dominates the window as a fading spike.

    A genuine steady grower ramps smoothly into its maximum, so a spike must
    jump sharply: the max exceeds 3x the median of the other days and either
    jumps >3x from the value two days before it, or (when it sits at the
    start of the window) is followed by a clear decline.
    """
    if len(vals) < 3:
        return False
    mx = max(vals)
    imx = vals.index(mx)
    others = [v for j, v in enumerate(vals) if j != imx]
    if mx <= 3.0 * max(1.0, statistics.median(others)):
        return False
    if imx >= 2:
        return mx > 3.0 * max(1.0, vals[imx - 2])
    return len(vals) > 1 and vals[imx + 1] < 0.7 * mx


def trend_slope(game):
    """Theil-Sen slope of log daily visits over the last 7 non-zero days.

    Returns None when the game has too little history.  This is the raw
    trend used for week-level signals; the projection may override it for
    spike games, but the week signal must see the raw trend.
    """
    daily = game["daily_visits"]
    nz = [i for i, v in enumerate(daily) if v > 0]
    if len(nz) < MIN_NZ:
        return None
    use = nz[-WINDOW:]
    vals = [daily[i] for i in use]
    xs = list(range(len(use)))
    ys = [math.log(max(1, v)) for v in vals]
    return theil_sen(xs, ys)


def project(game):
    """Projected total visits 30 days after the snapshot.

    Returns (projection, log-slope).  The slope is 0.0 for spike games, whose
    projection comes from the decay model instead.
    """
    daily = game["daily_visits"]
    visits = game["visits"]
    nz = [i for i, v in enumerate(daily) if v > 0]
    if len(nz) < MIN_NZ:
        return None, None
    use = nz[-WINDOW:]
    vals = [daily[i] for i in use]

    if is_spike(vals):
        # Fading spike: baseline plus a tail that halves each day.
        base = statistics.median([v for v in vals if v != max(vals)])
        last = vals[-1]
        excess = max(0.0, last - base)
        tail = 0.0
        for t in range(1, 31):
            tail += base + excess * (0.5 ** t)
        return visits + tail, 0.0

    slope = trend_slope(game)
    level = statistics.median(vals[-3:])
    r_eff = slope * SHRINK * (1.0 + QUAL_W * (quality(game) - 0.5))
    r_eff = max(R_MIN, min(R_MAX, r_eff))
    total = 0.0
    for t in range(1, 31):
        total += min(level * CAP_MULT, level * math.exp(r_eff * t))
    return visits + total, slope


def week_is_dead(games, slopes):
    """True when the week looks like one where nothing breaks out.

    Two platform-wide signals, both computed over eligible games only:
    the share of games whose recent trend is clearly positive, and the
    drift of total daily visits (last 7 days vs first 7).
    """
    if not slopes:
        return True
    frac_pos = sum(1 for s in slopes if s > 0.05) / len(slopes)
    totals = [0] * 14
    for g in games:
        d = g["daily_visits"]
        for i in range(min(14, len(d))):
            totals[i] += d[i]
    first = sum(totals[:7])
    drift = sum(totals[7:]) / first if first > 0 else 1.0
    return frac_pos < DEAD_FRAC and drift < DEAD_DRIFT


def rank(snapshot):
    games = [g for g in snapshot.get("games", []) if g["visits"] < 25000]
    scored = []
    raw_slopes = []
    for g in games:
        s = trend_slope(g)
        if s is not None:
            raw_slopes.append(s)
        proj, slope = project(g)
        if proj is None:
            continue
        scored.append((proj, slope, g["id"]))
    dead = week_is_dead(games, raw_slopes)
    picks = []
    for proj, slope, gid in sorted(scored, key=lambda x: (-x[0], x[2])):
        if proj < THRESH:
            continue
        if dead and slope < DEAD_SLOPE:
            continue
        picks.append(gid)
        if len(picks) >= 10:
            break
    return picks


def find_paths(argv):
    """Resolve (input_path, output_path) for the grader and for local runs.

    The grader runs `python3 main.py` with no arguments.  Where the snapshot
    lives depends on the driver: the process driver remaps the case into
    scratch directories named by MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR,
    while the server sandbox mounts it at /input/<id>.in with the answer
    expected at /output/<id>.out.  Explicit argv paths (local runs) win over
    both.
    """
    if len(argv) >= 3:
        return argv[1], argv[2]
    if len(argv) == 2:
        inp = argv[1]
        stem = os.path.splitext(os.path.basename(inp))[0]
        out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
        return inp, os.path.join(out_dir, stem + ".out")

    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    for in_dir in (os.environ.get("MAKEFUN_INPUT_DIR"), "/input"):
        if in_dir and os.path.isdir(in_dir):
            names = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
            if names:
                stem = os.path.splitext(names[0])[0]
                return os.path.join(in_dir, names[0]), os.path.join(out_dir, stem + ".out")
    # Last resort (local debugging): a snapshot next to the script.
    return "/input/input.in", os.path.join(out_dir, "output.out")


def main(argv):
    in_path, out_path = find_paths(argv)
    try:
        with open(in_path, "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
    except Exception:
        snapshot = {"games": []}
    try:
        ranked = rank(snapshot)
    except Exception:
        ranked = []
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": ranked}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
