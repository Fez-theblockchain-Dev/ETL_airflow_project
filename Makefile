.DEFAULT_GOAL := help
SHELL := /bin/bash

COMPOSE := docker compose
DAG_ID  := crypto_prices_daily
DAYS    ?= 365
PYTHON  ?= python3.12
PY      ?= .venv/bin/python

.PHONY: help
help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# --- Setup --------------------------------------------------------------------
.PHONY: setup
setup: ## Create .env and a local virtualenv with dev dependencies
	@test -f .env || cp .env.example .env
	$(PYTHON) -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -r requirements/dev.txt -r dashboard/requirements.txt

# --- Stack --------------------------------------------------------------------
.PHONY: up
up: ## Build and start Postgres, Airflow and the dashboard
	@test -f .env || cp .env.example .env
	$(COMPOSE) up -d --build
	@echo "Airflow UI:  http://localhost:8080   (admin / admin)"
	@echo "Dashboard:   http://localhost:8501"

.PHONY: down
down: ## Stop the stack (keeps data)
	$(COMPOSE) down

.PHONY: clean
clean: ## Stop the stack and DELETE all volumes (warehouse data, Airflow metadata)
	$(COMPOSE) down -v

.PHONY: logs
logs: ## Tail logs from all services
	$(COMPOSE) logs -f --tail=100

.PHONY: ps
ps: ## Show service status
	$(COMPOSE) ps

# --- Pipeline -----------------------------------------------------------------
.PHONY: trigger
trigger: ## Trigger an incremental DAG run (last 7 days)
	$(COMPOSE) exec airflow-scheduler airflow dags trigger $(DAG_ID)

.PHONY: backfill
backfill: ## Trigger a DAG run that loads DAYS of history (default 365)
	$(COMPOSE) exec airflow-scheduler airflow dags trigger $(DAG_ID) --conf '{"lookback_days": $(DAYS)}'

.PHONY: run-local
run-local: ## Run the pipeline once without Airflow (needs WAREHOUSE_DSN)
	set -a; source .env; set +a; PYTHONPATH=src $(PY) -m crypto_etl --days $(DAYS)

.PHONY: psql
psql: ## Open psql on the warehouse as the ETL user
	$(COMPOSE) exec postgres psql -U $${WAREHOUSE_USER:-etl} -d warehouse

.PHONY: snapshot
snapshot: ## Export the marts to CSV so the dashboard can run without a database
	set -a; source .env; set +a; $(PY) scripts/export_snapshot.py

# --- Quality ------------------------------------------------------------------
.PHONY: lint
lint: ## Lint and check formatting
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

.PHONY: format
format: ## Auto-format and fix lint issues
	$(PY) -m ruff format .
	$(PY) -m ruff check --fix .

.PHONY: test
test: ## Unit tests (no database or Airflow needed)
	$(PY) -m pytest -m "not integration and not airflow"

.PHONY: test-integration
test-integration: ## Integration tests against a disposable warehouse_test DB (stack must be up)
	$(COMPOSE) exec -T postgres psql -U postgres -tc "SELECT 1 FROM pg_database WHERE datname='warehouse_test'" | grep -q 1 \
	  || $(COMPOSE) exec -T postgres psql -U postgres -c "CREATE DATABASE warehouse_test OWNER $${WAREHOUSE_USER:-etl}"
	set -a; source .env; set +a; $(PY) -m pytest -m integration -v

.PHONY: test-dags
test-dags: ## Check the running Airflow parsed every DAG without import errors
	$(COMPOSE) exec airflow-scheduler airflow dags list-import-errors
