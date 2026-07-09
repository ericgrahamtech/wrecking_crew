# SPEC — Fantasy Points Site

Build a small web app that recomputes every NFL player's fantasy points under
custom scoring rules and ranks them. This spec is the input to the crew; the
crew builds the site into the project directory.

## Stack

- **Backend:** FastAPI (Python), serving a JSON API and the static page.
- **Frontend:** one static HTML page with vanilla CSS/JS (no build step, no
  framework). It calls the API with `fetch`.
- No LLMs anywhere in the finished site. It must run as a plain web app.

## Data

- The data is already fetched at `data/player_stats.parquet` (weekly player
  stats, seasons 2011–2025). Read it with pandas. **Do not fetch anything at
  runtime and do not modify the parquet file.**
- The site reads the file once on startup (or per request is fine — it's local).
- Relevant columns (all are weekly per-player rows):
  - Identity: `player_id`, `player_display_name`, `position`, `team`, `season`, `week`
  - Passing: `passing_yards`, `passing_tds`, `passing_interceptions`, `passing_2pt_conversions`
  - Rushing: `rushing_yards`, `rushing_tds`, `rushing_2pt_conversions`, `rushing_fumbles_lost`
  - Receiving: `receptions`, `receiving_yards`, `receiving_tds`, `receiving_2pt_conversions`, `receiving_fumbles_lost`
  - QB fumbles: `sack_fumbles_lost`
- Aggregate weekly rows into a season total per player before scoring. Default
  to the most recent season present in the data; a season selector is optional.
- Total fumbles lost = `rushing_fumbles_lost` + `receiving_fumbles_lost` + `sack_fumbles_lost`.

## Scoring rules (form, pre-filled with these standard defaults)

| Rule | Default |
|---|---|
| Passing yards per point | 25 (i.e. 0.04 pts/yard) |
| Passing TD | 4 |
| Interception | −2 |
| Rushing yards per point | 10 (0.1 pts/yard) |
| Rushing TD | 6 |
| Reception (PPR) | 1 |
| Receiving yards per point | 10 (0.1 pts/yard) |
| Receiving TD | 6 |
| 2-point conversion | 2 |
| Fumble lost | −2 |

The user may edit any of these before computing. Points are computed from the
season-total stats using the submitted rules.

## Roster requirements (form, pre-filled)

Slot counts, default: **QB 1, RB 2, WR 2, TE 1, FLEX 1** (FLEX = RB/WR/TE).

Roster requirements drive the **position-rank display** and the **startable
cutoff**: for each position, a player is "startable" if their position rank is
within the number of players that many slots implies (treat the counts as a
single-team baseline). Replacement-level baseline is a stretch goal only — skip
it for the first version.

## Output

For every player under the chosen rules, produce:
- total fantasy points (rounded to 1 decimal),
- overall rank (1 = highest points),
- position rank (rank within the player's position),
- a startable flag from the roster rules.

Player search: typing a name shows that player's line, e.g.
"Tyreek Hill → 287.4 pts, WR4, #12 overall".

## API (suggested shape)

- `GET /` → serves the static page.
- `GET /api/defaults` → the default scoring rules and roster counts.
- `POST /api/rankings` → body `{ "scoring": {...}, "roster": {...}, "season": 2025 }`;
  returns the ranked player list with points, overall rank, position rank, and
  startable flag. The frontend can do name search client-side over this list.

## Definition of done

- `pip`-installable/runnable: `uvicorn` (or `python -m ...`) serves the page.
- Changing a scoring rule and resubmitting changes the rankings.
- Searching a known player (e.g. Tyreek Hill) returns their points and ranks.
- QA has pytest tests covering the scoring math on a small hand-checked example.
- QA runs an integration smoke test against the real app: start the server in
  the background (e.g. `uvicorn main:app &` with a `sleep` to let it boot, or
  `timeout 30 uvicorn ...`), then `curl` `GET /api/defaults` and
  `POST /api/rankings` with the default body, and verify the responses contain
  the expected keys (the scoring rules, the roster counts, and a non-empty
  ranked player list with points and ranks). Kill the server when done.
- QA verifies the frontend/backend contract: the URLs, methods, and JSON field
  names the page's JavaScript uses in its `fetch` calls must match the routes
  and response models in `main.py` exactly — including where the served
  `index.html` actually lives (the file mounted at `GET /` must be the real UI,
  not a placeholder). File a clear bug report if anything is mismatched.

## Out of scope

VOR curves, ADP, SHAP, ML projections, sensitivity analysis, draft history,
multi-season toggles beyond a simple selector, authentication.
