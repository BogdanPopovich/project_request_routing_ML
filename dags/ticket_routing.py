import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from airflow import DAG
from airflow.models.baseoperator import chain
from airflow.operators.python import PythonOperator, get_current_context

KOREN = Path(__file__).resolve().parents[1]


def vipolnit(shag: str):
    kontekst = get_current_context()
    nastroyki = kontekst["dag_run"].conf or {}
    variant = nastroyki.get("variant", "candidate")
    identifikator = nastroyki.get("run_id", "candidate")
    python_bin = os.environ["ROUTER_PYTHON"]
    subprocess.run(
        [python_bin, "-m", "pipeline", shag, "--variant", variant, "--run-id", identifikator],
        cwd=KOREN,
        check=True,
    )


with DAG(
    dag_id="ticket_routing",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    max_active_runs=1,
) as marshrutizatsiya:
    shagi = [PythonOperator(task_id=shag, python_callable=vipolnit, op_kwargs={"shag": shag})
              for shag in ("prepare", "evaluate", "validate", "publish")]
    chain(*shagi)
