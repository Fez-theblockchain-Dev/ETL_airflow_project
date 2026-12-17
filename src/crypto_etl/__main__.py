"""Run the pipeline without Airflow: ``python -m crypto_etl --days 365``."""

from __future__ import annotations

import argparse
import logging
from datetime import datetime, timezone

from crypto_etl import config, pipeline


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--days",
        type=int,
        default=config.DEFAULT_LOOKBACK_DAYS,
        help="number of complete days to (re)load, ending yesterday (UTC)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    now = datetime.now(timezone.utc)
    window = pipeline.plan_window(now, args.days)
    run_id = f"cli__{now:%Y%m%dT%H%M%S}"
    pipeline.run_all(config.warehouse_dsn(), window, run_id)


if __name__ == "__main__":
    main()
