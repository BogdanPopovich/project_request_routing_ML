#!/usr/bin/env bash
set -euo pipefail

koren="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$koren"
python_bin="${ROUTER_PYTHON311:-python3.11}"
"$python_bin" -c 'import sys; assert sys.version_info[:2] == (3, 11), "Нужен Python 3.11"'
"$python_bin" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
"$python_bin" -m venv .airflow-venv
.airflow-venv/bin/python -m pip install "apache-airflow==2.10.5" \
  --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.11.txt"
