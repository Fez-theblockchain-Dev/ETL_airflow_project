#!/usr/bin/env bash
# Runs once, on first start of the Postgres volume.
# Creates two isolated databases on one server:
#   airflow    Airflow metadata (owned by AIRFLOW_DB_USER)
#   warehouse  analytics warehouse (owned by WAREHOUSE_USER), plus a read-only
#              DASHBOARD_USER that can only SELECT from the marts and audit schemas.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<-SQL
    CREATE ROLE ${AIRFLOW_DB_USER} LOGIN PASSWORD '${AIRFLOW_DB_PASSWORD}';
    CREATE DATABASE airflow OWNER ${AIRFLOW_DB_USER};

    CREATE ROLE ${WAREHOUSE_USER} LOGIN PASSWORD '${WAREHOUSE_PASSWORD}';
    CREATE DATABASE warehouse OWNER ${WAREHOUSE_USER};

    CREATE ROLE ${DASHBOARD_USER} LOGIN PASSWORD '${DASHBOARD_PASSWORD}';
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname warehouse <<-SQL
    REVOKE ALL ON DATABASE warehouse FROM PUBLIC;
    GRANT CONNECT ON DATABASE warehouse TO ${WAREHOUSE_USER}, ${DASHBOARD_USER};
    REVOKE CREATE ON SCHEMA public FROM PUBLIC;

    -- Schemas are owned by the ETL role; the dashboard role gets read access to
    -- the presentation layers only, including tables created in the future.
    SET ROLE ${WAREHOUSE_USER};
    CREATE SCHEMA IF NOT EXISTS raw;
    CREATE SCHEMA IF NOT EXISTS staging;
    CREATE SCHEMA IF NOT EXISTS marts;
    CREATE SCHEMA IF NOT EXISTS audit;
    GRANT USAGE ON SCHEMA marts, audit TO ${DASHBOARD_USER};
    ALTER DEFAULT PRIVILEGES IN SCHEMA marts, audit GRANT SELECT ON TABLES TO ${DASHBOARD_USER};
    RESET ROLE;
SQL
