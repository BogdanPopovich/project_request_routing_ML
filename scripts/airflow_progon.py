import argparse
import json
from pathlib import Path

from airflow.models import DagBag
from airflow.utils.state import DagRunState, TaskInstanceState

razbor_argumentov = argparse.ArgumentParser()
razbor_argumentov.add_argument("variant", choices=("baseline", "previous", "candidate", "degraded"))
razbor_argumentov.add_argument("expected", choices=("released", "blocked"))
argumenty = razbor_argumentov.parse_args()
koren = Path(__file__).resolve().parents[1]
nabor_dagov = DagBag(dag_folder=str(koren / "dags"), include_examples=False)
tsepochka = nabor_dagov.get_dag("ticket_routing")
if not tsepochka or nabor_dagov.import_errors:
    raise RuntimeError(nabor_dagov.import_errors)

zavisimosti = {zadacha.task_id: sorted(zadacha.downstream_task_ids) for zadacha in tsepochka.tasks}
assert zavisimosti == {"prepare": ["evaluate"], "evaluate": ["validate"], "validate": ["publish"], "publish": []}
zapusk = tsepochka.test(
    run_conf={"variant": argumenty.variant, "run_id": argumenty.variant},
)
zadachi = {zadacha.task_id: zadacha.state for zadacha in zapusk.get_task_instances()}
sostoyanie = {"dag_id": tsepochka.dag_id, "run_id": zapusk.run_id, "state": zapusk.state,
              "dependencies": zavisimosti, "tasks": zadachi}
print("DAG_RESULT=" + json.dumps(sostoyanie), flush=True)

if argumenty.expected == "blocked":
    assert zapusk.state == DagRunState.FAILED, sostoyanie
    assert zadachi["prepare"] == zadachi["evaluate"] == TaskInstanceState.SUCCESS, sostoyanie
    assert zadachi["validate"] == TaskInstanceState.FAILED, sostoyanie
    assert zadachi["publish"] == TaskInstanceState.UPSTREAM_FAILED, sostoyanie
else:
    assert zapusk.state == DagRunState.SUCCESS, sostoyanie
    assert all(status == TaskInstanceState.SUCCESS for status in zadachi.values()), zadachi
