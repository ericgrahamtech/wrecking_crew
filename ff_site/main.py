"""
FastAPI application for fantasy football rankings.

=============================================================================
API CONTRACT (frontend must match this exactly)
=============================================================================

GET /
    Returns the static frontend (frontend/index.html) as HTML.

GET /api/defaults
    Returns default scoring rules and default roster requirements.
    Response JSON shape:
        {
          "scoring": {
              "pass_yds_per_pt": 25,
              "pass_td": 4,
              "int": -2,
              "rush_yds_per_pt": 10,
              "rush_td": 6,
              "reception": 0.5,
              "rec_yds_per_pt": 10,
              "rec_td": 6,
              "two_pt": 2,
              "fumble": -2
          },
          "roster": {
              "QB": 1,
              "RB": 2,
              "WR": 2,
              "TE": 1,
              "FLEX": 1
          },
          "season": 2025
        }

POST /api/rankings
    Request body JSON shape:
        {
          "scoring": { ... same keys as above, all optional, missing keys
                       fall back to defaults ... },
          "roster": { "QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1 },
          "season": 2025
        }
    All fields are optional; omitted fields fall back to defaults, and if
    `season` has no data available, the most recent season present in the
    underlying data file is used instead.

    Response JSON shape: a JSON list of player objects, sorted by points
    descending (overall_rank ascending):
        [
          {
            "player_id": "00-0033040",
            "name": "Tyreek Hill",
            "position": "WR",
            "team": "MIA",
            "points": 287.4,
            "overall_rank": 12,
            "position_rank": 4,
            "startable": true
          },
          ...
        ]

Field names above (scoring, roster, season, player_id, name, position,
team, points, overall_rank, position_rank, startable) are the exact
contract the frontend (task 3) must use.
=============================================================================
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from data_loader import get_default_season, get_ranked_players
from scoring import DEFAULT_SCORING_RULES

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "frontend"
INDEX_HTML_PATH = FRONTEND_DIR / "index.html"

# Default roster requirements, matching the spec table exactly:
#   QB 1, RB 2, WR 2, TE 1, FLEX 1
DEFAULT_ROSTER: Dict[str, int] = {
    "QB": 1,
    "RB": 2,
    "WR": 2,
    "TE": 1,
    "FLEX": 1,
}

# Positions that are allowed to fill the shared FLEX slot(s).
FLEX_ELIGIBLE_POSITIONS = ("RB", "WR", "TE")

app = FastAPI(title="Fantasy Football Rankings API")


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------
class ScoringRules(BaseModel):
    """All fields optional; any field omitted from a request falls back to
    the library default for that rule (see scoring.DEFAULT_SCORING_RULES)."""

    pass_yds_per_pt: Optional[float] = None
    pass_td: Optional[float] = None
    int: Optional[float] = None
    rush_yds_per_pt: Optional[float] = None
    rush_td: Optional[float] = None
    reception: Optional[float] = None
    rec_yds_per_pt: Optional[float] = None
    rec_td: Optional[float] = None
    two_pt: Optional[float] = None
    fumble: Optional[float] = None

    def to_dict(self) -> Dict[str, float]:
        """Only the fields the caller actually set, for merging with
        defaults (so unset fields don't clobber defaults with None)."""
        return {k: v for k, v in self.model_dump().items() if v is not None}


class RosterRequirements(BaseModel):
    """All fields optional; any field omitted falls back to the default
    roster requirement (QB 1, RB 2, WR 2, TE 1, FLEX 1)."""

    QB: Optional[int] = None
    RB: Optional[int] = None
    WR: Optional[int] = None
    TE: Optional[int] = None
    FLEX: Optional[int] = None

    def to_dict(self) -> Dict[str, int]:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class DefaultsResponse(BaseModel):
    scoring: Dict[str, float]
    roster: Dict[str, int]
    season: int


class RankingsRequest(BaseModel):
    scoring: Optional[ScoringRules] = Field(default=None)
    roster: Optional[RosterRequirements] = Field(default=None)
    season: Optional[int] = Field(default=None)


class PlayerRanking(BaseModel):
    player_id: str
    name: Optional[str]
    position: Optional[str]
    team: Optional[str]
    points: float
    overall_rank: int
    position_rank: int
    startable: bool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _merge_roster(roster: Optional[RosterRequirements]) -> Dict[str, int]:
    merged = dict(DEFAULT_ROSTER)
    if roster is not None:
        merged.update(roster.to_dict())
    return merged


def _apply_startable_flags(players: List[dict], roster: Dict[str, int]) -> List[dict]:
    """Mark each player as startable or not, given roster requirements.

    Interpretation of FLEX (documented, reasonable choice):
      - Each non-FLEX position (QB, RB, WR, TE) gets its own dedicated
        startable slots equal to `roster[POS]`, filled by that position's
        top players by position_rank.
      - FLEX slots (roster["FLEX"]) are *extra* startable slots shared
        across RB/WR/TE only (not QB, per standard fantasy football rules).
        They are filled by whichever RB/WR/TE players were NOT already
        counted as startable via their dedicated position slots, taken in
        order of highest overall rank (i.e. best remaining points) first,
        until the FLEX slots are used up.
      - A player is "startable" if they fill a dedicated position slot OR
        one of the shared FLEX slots.
    """
    flex_slots = roster.get("FLEX", 0) or 0

    # Step 1: dedicated position slots.
    for player in players:
        pos = player["position"]
        slot_count = roster.get(pos, 0) or 0
        player["startable"] = player["position_rank"] <= slot_count

    # Step 2: FLEX slots shared by RB/WR/TE, filled by best remaining
    # overall rank among players not already startable.
    if flex_slots > 0:
        flex_candidates = [
            p
            for p in players
            if p["position"] in FLEX_ELIGIBLE_POSITIONS and not p["startable"]
        ]
        # `players` list is already sorted by overall_rank ascending
        # (best first), so flex_candidates preserves that order.
        for player in flex_candidates[:flex_slots]:
            player["startable"] = True

    return players


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/")
def read_index():
    """Serve the real static frontend index.html."""
    if not INDEX_HTML_PATH.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Frontend not found at {INDEX_HTML_PATH}",
        )
    return FileResponse(INDEX_HTML_PATH, media_type="text/html")


@app.get("/api/defaults", response_model=DefaultsResponse)
def get_defaults():
    """Return default scoring rules and default roster requirements."""
    return DefaultsResponse(
        scoring=dict(DEFAULT_SCORING_RULES),
        roster=dict(DEFAULT_ROSTER),
        season=get_default_season(),
    )


@app.post("/api/rankings", response_model=List[PlayerRanking])
def post_rankings(request: RankingsRequest):
    """Compute ranked fantasy football player list for the given scoring
    rules, roster requirements, and season."""
    scoring_overrides = request.scoring.to_dict() if request.scoring else {}
    roster = _merge_roster(request.roster)
    season = request.season

    try:
        players = get_ranked_players(season=season, scoring_rules=scoring_overrides)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    players = _apply_startable_flags(players, roster)

    return [PlayerRanking(**p) for p in players]


# Allow `python main.py` as a convenience, in addition to
# `uvicorn main:app --reload`.
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
