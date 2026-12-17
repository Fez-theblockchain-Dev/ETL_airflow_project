"""DAG integrity: the DAG file imports cleanly and is wired the way we expect."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("airflow")
pytestmark = pytest.mark.airflow

try:  # Airflow >= 3.1
    from airflow.dag_processing.dagbag import DagBag
except ImportError:  # pragma: no cover
    from airflow.models import DagBag

DAGS_DIR = Path(__file__).resolve().parents[1] / "dags"


@pytest.fixture(scope="module")
def dagbag():
    return DagBag(dag_folder=str(DAGS_DIR))


def test_no_import_errors(dagbag):
    assert dagbag.import_errors == {}


def test_crypto_dag_structure(dagbag):
    dag = dagbag.get_dag("crypto_prices_daily")
    assert dag is not None
    assert set(dag.task_ids) == {
        "ensure_schema",
        "plan_window",
        "extract",
        "stage",
        "build_marts",
        "quality_gate",
    }
    assert dag.max_active_runs == 1
    assert dag.catchup is False
    assert dag.get_task("extract").upstream_task_ids == {"ensure_schema", "plan_window"}
    assert dag.get_task("quality_gate").upstream_task_ids >= {"build_marts"}


def test_every_task_retries(dagbag):
    dag = dagbag.get_dag("crypto_prices_daily")
    assert all(t.retries >= 1 for t in dag.tasks)
