"""Export the dashboard's queries to CSV so it can run without a database.

    DASHBOARD_DSN=postgresql://... python scripts/export_snapshot.py

Writes dashboard/sample_data/*.csv. Deploying the dashboard (for example on Streamlit
Community Cloud) without DASHBOARD_DSN makes it read these files instead.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))

import data  # noqa: E402


def main() -> None:
    if not os.getenv("DASHBOARD_DSN"):
        sys.exit("Set DASHBOARD_DSN (see .env.example) to export from the warehouse.")
    data.SNAPSHOT_DIR.mkdir(exist_ok=True)
    for name in data.QUERIES:
        df = data.load(name)
        path = data.SNAPSHOT_DIR / f"{name}.csv"
        df.to_csv(path, index=False)
        print(f"wrote {len(df):>6} rows -> {path.relative_to(Path.cwd())}")


if __name__ == "__main__":
    main()
