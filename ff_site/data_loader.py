"""
Data access layer for fantasy football rankings.

Responsibilities:
    * Load data/player_stats.parquet with pandas exactly once at import
      time (module-level global). We never fetch data from the network
      and we never write back to the parquet file.
    * Aggregate weekly rows into season totals per player.
    * Expose simple, side-effect-free functions the API layer (main.py,
      task 2) can call to get a ranked list of players for a given season
      and scoring configuration.

The heavy lifting of "what are fantasy points given stats + rules" lives
in scoring.py and stays pure/testable. This module is only concerned with
finding, cleaning, and aggregating the underlying data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

import pandas as pd

from scoring import calculate_fantasy_points, merge_with_defaults

PARQUET_PATH = Path(__file__).resolve().parent / "data" / "player_stats.parquet"

# Columns we need for identity/grouping, expressed as a preference-ordered
# list of possible source column names because different versions of the
# nflverse player_stats schema use slightly different names.
_TEAM_COLUMN_CANDIDATES = ("team", "recent_team", "recent_team_abbr")
_SEASON_COLUMN_CANDIDATES = ("season", "season_year")
_INTERCEPTIONS_COLUMN_CANDIDATES = ("passing_interceptions", "interceptions")

# Fumbles-lost components that get summed into a single `fumbles_lost`.
_FUMBLE_LOST_COLUMNS = (
    "rushing_fumbles_lost",
    "receiving_fumbles_lost",
    "sack_fumbles_lost",
)

# Any column matching one of these is a two-point-conversion column and
# gets summed into a single `two_pt_conversions` total.
_TWO_PT_COLUMN_CANDIDATES = (
    "passing_2pt_conversions",
    "rushing_2pt_conversions",
    "receiving_2pt_conversions",
)

# Raw stat columns (weekly) that should simply be summed across weeks to
# produce a season total. We only sum ones that actually exist in the file.
_SUM_COLUMNS = (
    "passing_yards",
    "passing_tds",
    "rushing_yards",
    "rushing_tds",
    "receptions",
    "receiving_yards",
    "receiving_tds",
    *_INTERCEPTIONS_COLUMN_CANDIDATES,
    *_FUMBLE_LOST_COLUMNS,
    *_TWO_PT_COLUMN_CANDIDATES,
)

# Identity columns: not summed, just carried through (first non-null value
# per player-season, e.g. most recent team/position that week).
_IDENTITY_COLUMN_CANDIDATES = (
    "player_display_name",
    "player_name",
    "position",
    *_TEAM_COLUMN_CANDIDATES,
)


def _find_column(df: pd.DataFrame, candidates: Iterable[str]) -> Optional[str]:
    """Return the first column name from `candidates` present in df, else None."""
    for name in candidates:
        if name in df.columns:
            return name
    return None


def _load_raw_stats() -> pd.DataFrame:
    """Load the parquet file exactly once. Read-only: never mutates or
    writes the source file."""
    if not PARQUET_PATH.exists():
        raise FileNotFoundError(f"Could not find player stats file at {PARQUET_PATH}")
    return pd.read_parquet(PARQUET_PATH)


# Module-level singleton, loaded once at import/startup time.
_RAW_DF: pd.DataFrame = _load_raw_stats()

# Resolve the real season/team/interception column names once, up front.
_SEASON_COL = _find_column(_RAW_DF, _SEASON_COLUMN_CANDIDATES)
_TEAM_COL = _find_column(_RAW_DF, _TEAM_COLUMN_CANDIDATES)
_INT_COL = _find_column(_RAW_DF, _INTERCEPTIONS_COLUMN_CANDIDATES)
_NAME_COL = _find_column(_RAW_DF, ("player_display_name", "player_name"))

if _SEASON_COL is None:
    raise ValueError(
        "player_stats.parquet has no recognizable season column "
        f"(looked for {_SEASON_COLUMN_CANDIDATES})"
    )


def get_available_seasons() -> list:
    """All distinct seasons present in the data, sorted ascending."""
    return sorted(_RAW_DF[_SEASON_COL].dropna().unique().tolist())


def get_default_season():
    """The most recent season present in the data."""
    return max(get_available_seasons())


def _aggregate_season_totals(season) -> pd.DataFrame:
    """Build one row per player_id with season-total stats for `season`.

    Returned columns:
        player_id, player_display_name, position, team,
        passing_yards, passing_tds, passing_interceptions,
        rushing_yards, rushing_tds,
        receptions, receiving_yards, receiving_tds,
        two_pt_conversions, fumbles_lost
    """
    season_df = _RAW_DF[_RAW_DF[_SEASON_COL] == season]
    if season_df.empty:
        raise ValueError(f"No data found for season={season!r}")

    if "player_id" not in season_df.columns:
        raise ValueError("player_stats.parquet is missing a 'player_id' column")

    sum_cols = [c for c in _SUM_COLUMNS if c in season_df.columns]
    numeric_totals = (
        season_df.groupby("player_id")[sum_cols].sum(min_count=1).fillna(0.0)
        if sum_cols
        else pd.DataFrame(index=season_df["player_id"].unique())
    )

    # Identity fields: take the last non-null value per player (their most
    # recent team/position/display name that season).
    identity_cols = [c for c in _IDENTITY_COLUMN_CANDIDATES if c in season_df.columns]
    if identity_cols:
        identity = (
            season_df.sort_values(by=[c for c in (_SEASON_COL,) if c in season_df.columns])
            .groupby("player_id")[identity_cols]
            .last()
        )
    else:
        identity = pd.DataFrame(index=numeric_totals.index)

    totals = identity.join(numeric_totals, how="outer").reset_index()

    # Normalize identity column names to the canonical names used downstream.
    rename_map = {}
    if _NAME_COL and _NAME_COL in totals.columns and _NAME_COL != "player_display_name":
        rename_map[_NAME_COL] = "player_display_name"
    if _TEAM_COL and _TEAM_COL in totals.columns and _TEAM_COL != "team":
        rename_map[_TEAM_COL] = "team"
    if rename_map:
        totals = totals.rename(columns=rename_map)

    for required in ("player_display_name", "position", "team"):
        if required not in totals.columns:
            totals[required] = None

    # Normalize interceptions column name.
    if _INT_COL and _INT_COL != "passing_interceptions":
        if _INT_COL in totals.columns:
            totals = totals.rename(columns={_INT_COL: "passing_interceptions"})
    if "passing_interceptions" not in totals.columns:
        totals["passing_interceptions"] = 0.0

    # Fumbles lost = sum of the three lost-fumble components that exist.
    present_fumble_cols = [c for c in _FUMBLE_LOST_COLUMNS if c in totals.columns]
    if present_fumble_cols:
        totals["fumbles_lost"] = totals[present_fumble_cols].fillna(0).sum(axis=1)
    else:
        totals["fumbles_lost"] = 0.0

    # Two point conversions = sum of passing/rushing/receiving 2pt columns.
    present_2pt_cols = [c for c in _TWO_PT_COLUMN_CANDIDATES if c in totals.columns]
    if present_2pt_cols:
        totals["two_pt_conversions"] = totals[present_2pt_cols].fillna(0).sum(axis=1)
    else:
        totals["two_pt_conversions"] = 0.0

    # Ensure every stat column the scoring engine needs is present.
    for stat_col in (
        "passing_yards",
        "passing_tds",
        "rushing_yards",
        "rushing_tds",
        "receptions",
        "receiving_yards",
        "receiving_tds",
    ):
        if stat_col not in totals.columns:
            totals[stat_col] = 0.0
        else:
            totals[stat_col] = totals[stat_col].fillna(0.0)

    keep_cols = [
        "player_id",
        "player_display_name",
        "position",
        "team",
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
    ]
    return totals[keep_cols]


# Simple in-process cache so repeated calls for the same season don't
# re-aggregate the whole file every time. Keyed by season value.
_season_totals_cache: dict = {}


def get_season_totals(season=None) -> pd.DataFrame:
    """Return season-total stats per player for `season` (defaults to the
    most recent season present in the data). Cached after first call."""
    if season is None:
        season = get_default_season()
    if season not in _season_totals_cache:
        _season_totals_cache[season] = _aggregate_season_totals(season)
    return _season_totals_cache[season].copy()


def get_ranked_players(season=None, scoring_rules: Optional[dict] = None) -> list:
    """Compute fantasy points for every player in `season` under
    `scoring_rules` (falls back to library defaults for any missing rule)
    and return a list of dicts sorted by points descending, with overall
    and position rank already attached.

    Each dict has the keys:
        player_id, name, position, team, points, overall_rank, position_rank

    `points` is rounded to 1 decimal place. This is the ranked list the
    API layer (task 2) builds its response from; it does NOT know about
    roster requirements or "startable" -- that's API/roster-specific logic
    layered on top by main.py.
    """
    if season is None:
        season = get_default_season()
    rules = merge_with_defaults(scoring_rules)

    totals = get_season_totals(season)

    stat_cols = [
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
    ]

    records = totals.to_dict(orient="records")
    results = []
    for row in records:
        stats = {k: row.get(k, 0.0) for k in stat_cols}
        points = calculate_fantasy_points(stats, rules)
        results.append(
            {
                "player_id": row["player_id"],
                "name": row.get("player_display_name"),
                "position": row.get("position"),
                "team": row.get("team"),
                "points": round(points, 1),
            }
        )

    # Overall rank: 1 = highest points. Ties broken by stable sort order.
    results.sort(key=lambda r: r["points"], reverse=True)
    for idx, row in enumerate(results, start=1):
        row["overall_rank"] = idx

    # Position rank: 1 = highest points within that position.
    position_counters: dict = {}
    # Need points-sorted order per position; since `results` is already
    # sorted by points desc overall, iterating in that order and assigning
    # sequential counts per position yields correct position ranks too.
    for row in results:
        pos = row["position"]
        position_counters[pos] = position_counters.get(pos, 0) + 1
        row["position_rank"] = position_counters[pos]

    return results
