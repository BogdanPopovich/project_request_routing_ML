#!/usr/bin/env bash
set -euo pipefail

koren="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$koren"

rezhim="${1:-all}"
case "$rezhim" in
  all|dag|docker|report) ;;
  *) printf '%s\n' 'Использование: bash scripts/proverka.sh [all|dag|docker|report]' >&2; exit 2 ;;
esac
if [[ "$rezhim" != all && -z "${ROUTER_RUNTIME:-}" ]]; then
  printf '%s\n' 'Для отдельных этапов укажите общий абсолютный путь ROUTER_RUNTIME.' >&2
  exit 2
fi

export ROUTER_PYTHON="${ROUTER_PYTHON:-$koren/.venv/bin/python}"
export ROUTER_RUNTIME="${ROUTER_RUNTIME:-$koren/runtime/demo-$(date -u +%Y%m%d-%H%M%S)-$$}"
export ROUTER_EVIDENCE="${ROUTER_EVIDENCE:-$koren/artifacts/progon}"
export AIRFLOW_HOME="$ROUTER_RUNTIME/airflow"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__EXECUTOR=SequentialExecutor
export AIRFLOW__LOGGING__COLORED_CONSOLE_LOG=False
export OPENBLAS_NUM_THREADS=1
export OMP_NUM_THREADS=1
python_airflow="${ROUTER_AIRFLOW_PYTHON:-$koren/.airflow-venv/bin/python}"
komanda_airflow="${ROUTER_AIRFLOW_CLI:-$koren/.airflow-venv/bin/airflow}"
otchety="$ROUTER_EVIDENCE"
konteyner=""
mkdir -p "$ROUTER_RUNTIME" "$otchety"

proverit_dag() {
  "$python_airflow" scripts/airflow_progon.py "$1" "$2" 2>&1 | tee "$otchety/airflow-$3.log"
}

progon_dagov() {
  "$ROUTER_PYTHON" -m pytest -q | tee "$otchety/pytest.log"
  "$komanda_airflow" db migrate > "$otchety/airflow-db.log" 2>&1
  proverit_dag baseline blocked baseline
  test ! -e "$ROUTER_RUNTIME/runs/baseline/publish.json"
  proverit_dag previous released previous
  proverit_dag candidate released candidate
  cp "$ROUTER_RUNTIME/releases/active.json" "$otchety/active.json"
  cp "$ROUTER_RUNTIME/runs/candidate/report.json" "$otchety/eval-candidate.json"

  proverit_dag degraded blocked degraded
  test ! -e "$ROUTER_RUNTIME/runs/degraded/publish.json"
  cmp "$ROUTER_RUNTIME/releases/active.json" "$otchety/active.json"

  proverit_dag candidate released repeat
  cmp "$ROUTER_RUNTIME/runs/candidate/report.json" "$otchety/eval-candidate.json"
  cmp "$ROUTER_RUNTIME/releases/active.json" "$otchety/active.json"
  printf '%s\n' 'Повтор сохранил отчёт, MLflow run ID и указатель активного выпуска.' > "$otchety/repeat.txt"
}

zavershit() {
  if [[ -n "$konteyner" ]]; then
    docker rm -f "$konteyner" > /dev/null
  fi
}

versiya_reliza() {
  "$ROUTER_PYTHON" -c 'import json, sys; from pathlib import Path; print(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["model_version"])' "$1"
}

proverit_konteyner() {
  local obraz="$1"
  local imya="$2"
  local versiya="$3"
  local zakreplennaya="$4"
  local adres
  konteyner="$(docker run --detach --cpus=1 --memory=512m \
    --mount "type=bind,source=$ROUTER_RUNTIME,target=/app/runtime,readonly" \
    --publish 127.0.0.1::8000 --env "ROUTER_VERSION=$zakreplennaya" "$obraz")"
  adres="$(docker port "$konteyner" 8000/tcp)"
  if ! "$ROUTER_PYTHON" scripts/smoke.py "http://$adres" "$versiya" > "$otchety/smoke-$imya.json"; then
    docker logs "$konteyner" > "$otchety/servis-$imya.log" 2>&1
    exit 1
  fi
  docker logs "$konteyner" > "$otchety/servis-$imya.log" 2>&1
  docker rm -f "$konteyner" > /dev/null
  konteyner=""
}

progon_konteynerov() {
  local kommit obraz kandidat previous
  kandidat="$(versiya_reliza "$ROUTER_RUNTIME/runs/candidate/publish.json")"
  previous="$(versiya_reliza "$ROUTER_RUNTIME/runs/previous/publish.json")"
  kommit="$("$ROUTER_PYTHON" -c 'from pipeline.__main__ import versiya_koda; print(versiya_koda())')"
  obraz="ticket-router:${kommit:0:12}"
  if [[ "$kommit" == archive ]]; then
    obraz="ticket-router:local"
  fi
  export MSYS_NO_PATHCONV=1
  docker build --build-arg "GIT_COMMIT=$kommit" -t "$obraz" . 2>&1 | tee "$otchety/docker-build.log"
  docker image inspect --format '{{.Id}}' "$obraz" > "$otchety/image-id.txt"
  printf '%s\n' "$obraz" > "$otchety/image-tag.txt"
  trap zavershit EXIT
  proverit_konteyner "$obraz" candidate "$kandidat" ""
  proverit_konteyner "$obraz" rollback "$previous" "$previous"
  proverit_konteyner "$obraz" restore "$kandidat" ""
}

if [[ "$rezhim" == all || "$rezhim" == dag ]]; then
  progon_dagov
fi
if [[ "$rezhim" == all || "$rezhim" == docker ]]; then
  progon_konteynerov
fi
if [[ "$rezhim" == all || "$rezhim" == report ]]; then
  "$ROUTER_PYTHON" -m scripts.svidetelstva
  printf 'Отчёт %s/rezultaty.md\n' "$otchety"
fi
