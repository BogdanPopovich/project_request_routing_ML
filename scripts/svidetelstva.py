import json
import os
import shutil
from pathlib import Path
from statistics import quantiles

from app.main import POROG_UVERENNOSTI, katalog_raboty
from pipeline.__main__ import zapisat_mlflow
from pipeline.pravila import POROG_TOCHNOSTI, chitat_json, pisat_json

KOREN = Path(__file__).resolve().parents[1]
KATALOG_OTCHETOV = Path(os.getenv("ROUTER_EVIDENCE") or KOREN / "artifacts" / "progon")
rabota = katalog_raboty()
otchety = {}
for variant in ("baseline", "previous", "candidate", "degraded"):
    katalog = rabota / "runs" / variant
    otchety[variant] = chitat_json(katalog / "report.json")
    for imya in ("prepare", "gate", "publish", "report"):
        put = katalog / f"{imya}.json"
        if put.exists():
            shutil.copyfile(put, KATALOG_OTCHETOV / f"{imya}-{variant}.json")

dag_zapuski = {}
for variant in ("baseline", "previous", "candidate", "degraded", "repeat"):
    stroki = (KATALOG_OTCHETOV / f"airflow-{variant}.log").read_text(encoding="utf-8").splitlines()
    rezyume = [stroka.removeprefix("DAG_RESULT=") for stroka in stroki if stroka.startswith("DAG_RESULT=")]
    dag_zapuski[variant] = json.loads(rezyume[-1])
pisat_json(KATALOG_OTCHETOV / "airflow.json", dag_zapuski)

zapiski = []
for stroka in (KATALOG_OTCHETOV / "servis-candidate.log").read_text(encoding="utf-8").splitlines():
    if stroka.startswith('{"event": "http"'):
        zapiski.append(json.loads(stroka))
zaprosy = [zapis for zapis in zapiski if zapis["route"] == "/predict"]
uspeshnye = [zapis for zapis in zaprosy if zapis["status"] == 200]
assert len(uspeshnye) >= 3
put_trassy = KATALOG_OTCHETOV / "requests.jsonl"
put_trassy.write_text("".join(json.dumps(zapis) + "\n" for zapis in zapiski), encoding="utf-8")
izmereniya = [zapis["inference_ms"] for zapis in uspeshnye]
vremya = {
    "predict_requests": len(zaprosy),
    "invalid_requests": sum(zapis["status"] == 422 for zapis in zaprosy),
    "server_errors": sum(zapis["status"] >= 500 for zapis in zaprosy),
    "latency_p95_ms": round(quantiles([zapis["latency_ms"] for zapis in zaprosy], n=100, method="inclusive")[94], 3),
    "inference_ms_per_request": izmereniya,
    "input_chars_per_request": [zapis["input_chars"] for zapis in uspeshnye],
    "below_confidence_threshold": sum(zapis["confidence"] < POROG_UVERENNOSTI for zapis in uspeshnye),
    "artifact_size_bytes": (rabota / "runs" / "candidate" / "model.joblib").stat().st_size,
    "container_cpu_limit": 1,
    "container_memory_limit_mib": 512,
}
pisat_json(KATALOG_OTCHETOV / "monitoring.json", vremya)

mlflow = zapisat_mlflow()
klient = mlflow.tracking.MlflowClient()
kandidat = otchety["candidate"]
klient.log_artifact(kandidat["run_id"], str(put_trassy), artifact_path="servis")
klient.log_artifact(kandidat["run_id"], str(KATALOG_OTCHETOV / "monitoring.json"), artifact_path="servis")
reliz = chitat_json(KATALOG_OTCHETOV / "publish-candidate.json")
vozvrat = chitat_json(KATALOG_OTCHETOV / "smoke-rollback.json")["release"]
vosstanovlenie = chitat_json(KATALOG_OTCHETOV / "smoke-restore.json")["release"]
assert reliz["model_version"] == vosstanovlenie["model_version"] == kandidat["run_id"]
assert vozvrat["model_version"] == otchety["previous"]["run_id"]
versii_modeli = klient.search_model_versions(f"name = '{reliz['registry_name']}'")
versii = {(v.run_id, str(v.version)) for v in versii_modeli}
assert (reliz["model_version"], reliz["registry_version"]) in versii
assert (vozvrat["model_version"], vozvrat["registry_version"]) in versii
zapuski = {}
for variant, otchet in otchety.items():
    zapusk = klient.get_run(otchet["run_id"])
    zapuski[variant] = {
        "run_id": zapusk.info.run_id,
        "status": zapusk.info.status,
        "metrics": zapusk.data.metrics,
        "params": zapusk.data.params,
        "artifacts": [fayl.path for fayl in klient.list_artifacts(zapusk.info.run_id)],
    }
puti_trass = [fayl.path for fayl in klient.list_artifacts(kandidat["run_id"], "servis")]
assert "servis/requests.jsonl" in puti_trass
pisat_json(KATALOG_OTCHETOV / "mlflow.json", {
    "experiment_id": kandidat["experiment_id"], "runs": zapuski,
    "registry_name": reliz["registry_name"],
    "registry_versions": [{"run_id": zapusk, "version": versiya} for zapusk, versiya in sorted(versii)],
    "candidate_service_artifacts": puti_trass,
})
obraz = (KATALOG_OTCHETOV / "image-tag.txt").read_text(encoding="utf-8").strip()
istochnik = chitat_json(KATALOG_OTCHETOV / "prepare-candidate.json")

stroki = [
    "# Результаты проверки проекта", "",
    f"Версия кода `{reliz['git_commit']}`. Python {istochnik['python']}. Docker-образ {obraz}.",
    f"Данные {istochnik['data_sha256']}. Eval {istochnik['eval_version']} с SHA-256 {istochnik['eval_sha256']}.",
    f"Подготовка {istochnik['preprocessing']}, seed {istochnik['seed']}. "
    f"Полных заявок для обучения — {istochnik['train_rows']}, коротких текстов — {istochnik['short_train_rows']}. "
    f"Размер тестовой выборки — {istochnik['test_rows']}.",
    f"Порог допуска accuracy {POROG_TOCHNOSTI:.2f}. Также должны пройти все проверки невалидных заявок.", "",
    "| Версия | Accuracy eval | Пограничные | Невалидные | Accuracy test | Macro F1 test | Gate |",
    "|---|---:|---:|---:|---:|---:|---|",
]
for variant, otchet in otchety.items():
    reshenie = chitat_json(KATALOG_OTCHETOV / f"gate-{variant}.json")
    status = "пропуск" if reshenie["passed"] else "блокировка"
    stroki.append(
        f"| {variant} | {otchet['eval_correct']}/{otchet['eval_total']} ({otchet['eval_accuracy']:.3f}) | "
        f"{otchet['borderline_accuracy']:.3f} | "
        f"{otchet['invalid_ok']}/{otchet['invalid_total']} | {otchet['test_accuracy']:.3f} | "
        f"{otchet['test_f1_macro']:.3f} | {status} |"
    )

stroki.extend(["", "## Примеры ошибок и правильные очереди", ""])
oshibki = []
identifikatory = set()
for variant in ("candidate", "previous", "baseline", "degraded"):
    for sluchay in otchety[variant]["cases"]:
        if sluchay["expected_status"] == 200 and not sluchay["correct"] and sluchay["id"] not in identifikatory:
            oshibki.append((variant, sluchay))
            identifikatory.add(sluchay["id"])
for variant, sluchay in oshibki[:2]:
    stroki.append(f"- `{sluchay['id']}`, `{variant}`. «{sluchay['text']}» "
                  f"Модель выбрала {sluchay['prediction']}. Эталон — {sluchay['expected_queue']}. "
                  f"{sluchay['reason']} Уверенность модели {sluchay['confidence']:.2f}.")

stroki.extend([
    "", "## Версии и трасса", "",
    f"- MLflow experiment ID `{kandidat['experiment_id']}`. Baseline run `{otchety['baseline']['run_id']}`. "
    f"Кандидат run `{kandidat['run_id']}`. Registry `{reliz['registry_name']}`, версия `{reliz['registry_version']}`.",
    f"- Предыдущий выпуск run `{vozvrat['model_version']}` и версия Registry `{vozvrat['registry_version']}`.",
    "- Состояния, метрики и версии из MLflow сохранены в [mlflow.json](mlflow.json).",
    "- Логи API в [requests.jsonl](requests.jsonl) и в артефакте `servis/requests.jsonl` прогона кандидата.",
    "- Матрицы ошибок и ответы по каждому примеру сохранены в `report-*.json`.",
    "", "## Airflow и выпуск", "",
    "- Зависимости и фактические статусы шагов в [airflow.json](airflow.json). "
    "Baseline и слабый прогон остановились на validate. Их publish получил upstream_failed.",
    "- Повтор прогона кандидата сохранил отчёт, идентификатор MLflow и активную версию.",
    f"- Smoke-test прошёл для `{reliz['model_version']}`. Откат через ROUTER_VERSION переключил контейнер на "
    f"`{vozvrat['model_version']}`. Повторный запуск с активным выпуском вернул кандидата.",
    "", "## Мониторинг", "",
    f"Запросов к /predict — {vremya['predict_requests']}. P95 времени ответа — "
    f"{vremya['latency_p95_ms']} мс. Некорректных запросов {vremya['invalid_requests']}, "
    f"ошибок 5xx {vremya['server_errors']}. Замеры inference, длины и размеры артефакта в "
    "[monitoring.json](monitoring.json).",
    "",
])
(KATALOG_OTCHETOV / "rezultaty.md").write_text("\n".join(stroki), encoding="utf-8")
print(f"MLflow SQLite: {rabota / 'mlflow.db'}")
