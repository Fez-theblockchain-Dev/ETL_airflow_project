"""Crypto market data ETL: Coinbase -> Postgres warehouse.

The package is orchestration-agnostic: every step is a plain function that takes a
database DSN, so it can be driven by Airflow (see ``dags/``), the CLI
(``python -m crypto_etl``), or tests.
"""

__version__ = "1.0.0"
