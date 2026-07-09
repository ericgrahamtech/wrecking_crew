"""One-time data pull: last 15 seasons of weekly player stats via nflreadpy."""
from pathlib import Path

import nflreadpy as nfl

stats = nfl.load_player_stats(list(range(2011, 2026)))
df = stats.to_pandas()

Path("data").mkdir(exist_ok=True)
df.to_parquet("data/player_stats.parquet")

print(f"saved {len(df):,} rows, seasons {df['season'].min()}-{df['season'].max()}")
print(df.columns.tolist())
