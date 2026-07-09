"""
Pure fantasy-football scoring logic.

This module has NO side effects: it does not read files, hit the network,
or depend on any global state. It only knows how to turn a dict of
season-total player statistics plus a dict of scoring rules into a
fantasy point total. This makes it trivial to unit test in isolation
(see task 4) and safe to import from both the data layer and the API layer.
"""

from __future__ import annotations

from typing import Mapping, MutableMapping

# ---------------------------------------------------------------------------
# Default scoring rules
# ---------------------------------------------------------------------------
# Keys match exactly what `calculate_fantasy_points` expects and what the
# `/api/defaults` endpoint (task 2) will hand back to the frontend.
DEFAULT_SCORING_RULES: dict = {
    "pass_yds_per_pt": 25,   # 1 point per 25 passing yards
    "pass_td": 4,            # points per passing TD
    "int": -2,                # points per interception thrown (negative)
    "rush_yds_per_pt": 10,   # 1 point per 10 rushing yards
    "rush_td": 6,             # points per rushing TD
    "reception": 0.5,         # points per reception (half-PPR)
    "rec_yds_per_pt": 10,    # 1 point per 10 receiving yards
    "rec_td": 6,              # points per receiving TD
    "two_pt": 2,               # points per 2-point conversion (any kind)
    "fumble": -2,              # points per fumble lost (negative)
}

# Stat keys that `calculate_fantasy_points` reads out of the `stats` mapping.
# Any missing key is treated as 0 so partial stat lines still score fine.
_REQUIRED_STAT_KEYS = (
    "passing_yards",
    "passing_tds",
    "passing_interceptions",
    "rushing_yards",
    "rushing_tds",
    "receptions",
    "receiving_yards",
    "receiving_tds",
    "two_pt_conversions",
    "fumbles_lost",
)


def _safe_div(numerator: float, denominator: float) -> float:
    """Divide, treating a zero (or missing) denominator as "no points" rather
    than raising a ZeroDivisionError. A scoring rule of 0 for a per-yard
    denominator is nonsensical but we don't want it to crash the engine."""
    if not denominator:
        return 0.0
    return numerator / denominator


def calculate_fantasy_points(stats: Mapping[str, float], rules: Mapping[str, float]) -> float:
    """Compute fantasy points for one player's season totals.

    Parameters
    ----------
    stats:
        A mapping containing season-total statistics. Expected keys (missing
        keys default to 0):
            passing_yards, passing_tds, passing_interceptions,
            rushing_yards, rushing_tds,
            receptions, receiving_yards, receiving_tds,
            two_pt_conversions (sum of ALL two point conversions: passing,
                rushing, and receiving),
            fumbles_lost (rushing_fumbles_lost + receiving_fumbles_lost +
                sack_fumbles_lost)
    rules:
        A mapping containing the scoring rules. Expected keys:
            pass_yds_per_pt, pass_td, int,
            rush_yds_per_pt, rush_td,
            reception, rec_yds_per_pt, rec_td,
            two_pt, fumble

    Returns
    -------
    float
        The total fantasy points for the player, unrounded. Callers that
        need a display value should round it themselves (e.g. to 1 decimal).

    This function is pure: it never mutates `stats` or `rules`, and it has
    no side effects, making it safe to call repeatedly and easy to test.
    """
    passing_yards = stats.get("passing_yards", 0) or 0
    passing_tds = stats.get("passing_tds", 0) or 0
    passing_interceptions = stats.get("passing_interceptions", 0) or 0

    rushing_yards = stats.get("rushing_yards", 0) or 0
    rushing_tds = stats.get("rushing_tds", 0) or 0

    receptions = stats.get("receptions", 0) or 0
    receiving_yards = stats.get("receiving_yards", 0) or 0
    receiving_tds = stats.get("receiving_tds", 0) or 0

    two_pt_conversions = stats.get("two_pt_conversions", 0) or 0
    fumbles_lost = stats.get("fumbles_lost", 0) or 0

    points = 0.0
    points += _safe_div(passing_yards, rules.get("pass_yds_per_pt", DEFAULT_SCORING_RULES["pass_yds_per_pt"]))
    points += passing_tds * rules.get("pass_td", DEFAULT_SCORING_RULES["pass_td"])
    points += passing_interceptions * rules.get("int", DEFAULT_SCORING_RULES["int"])

    points += _safe_div(rushing_yards, rules.get("rush_yds_per_pt", DEFAULT_SCORING_RULES["rush_yds_per_pt"]))
    points += rushing_tds * rules.get("rush_td", DEFAULT_SCORING_RULES["rush_td"])

    points += receptions * rules.get("reception", DEFAULT_SCORING_RULES["reception"])
    points += _safe_div(receiving_yards, rules.get("rec_yds_per_pt", DEFAULT_SCORING_RULES["rec_yds_per_pt"]))
    points += receiving_tds * rules.get("rec_td", DEFAULT_SCORING_RULES["rec_td"])

    points += two_pt_conversions * rules.get("two_pt", DEFAULT_SCORING_RULES["two_pt"])
    points += fumbles_lost * rules.get("fumble", DEFAULT_SCORING_RULES["fumble"])

    return points


def merge_with_defaults(rules: Mapping[str, float] | None) -> MutableMapping[str, float]:
    """Return a full rules dict, filling in any keys missing from `rules`
    with the library defaults. Does not mutate the input."""
    merged = dict(DEFAULT_SCORING_RULES)
    if rules:
        merged.update(rules)
    return merged
