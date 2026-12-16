import argparse
import csv
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from collections import Counter
from importlib.metadata import distributions, version
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import joblib
from pydantic import ValidationError
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import FeatureUnion, Pipeline

from app.main import KATEGORII, MAKS_TEKST, Zapros, katalog_raboty, predskazat
from pipeline.pravila import (
    POROG_TOCHNOSTI, RANDOM_STATE, VARIANTY, VERSIYA_EVAL, VERSIYA_PODGOTOVKI,
    chitat_json, khesh, fingerprint, pisat_json, propustit,
)

KOREN = Path(__file__).resolve().parents[1]
IMYA_DANNYKH = "aa_dataset-tickets-multi-lang-5-2-50-version.csv"
REVIZIYA_DANNYKH = "255c10d9cd3f9a3e3c128323efb1888e26077dd7"
ISTOCHNIK = f"https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets/resolve/{REVIZIYA_DANNYKH}/{IMYA_DANNYKH}"
KHESH_DANNYKH = "f187c090e59581c2bbf3aa1377c8db4dd647464ecf2ae51bf8966e42e0ed6bc0"
KOLICHESTVO_BAYT = 25_996_354
FAYL_EVAL = KOREN / "eval" / "v1.jsonl"
IMYA_MODELI = "ticket-router"
EKSPERIMENT = "ticket-routing"


def poluchit_csv() -> Path:
    ukazannyy = os.getenv("ROUTER_CSV")
    mestnyy = KOREN / "data" / IMYA_DANNYKH
    sosedniy = KOREN.parent / "dataset" / IMYA_DANNYKH
    put = Path(ukazannyy).resolve() if ukazannyy else next(
        (put for put in (mestnyy, sosedniy) if put.exists()), None
    )
    if put is not None:
        if not put.is_file() or put.stat().st_size != KOLICHESTVO_BAYT or khesh(put) != KHESH_DANNYKH:
            raise ValueError(f"Локальный CSV {put} должен совпадать с зафиксированной версией по SHA-256.")
        return put

    put = katalog_raboty() / "datasets" / IMYA_DANNYKH
    put.parent.mkdir(parents=True, exist_ok=True)
    if put.exists() and put.stat().st_size == KOLICHESTVO_BAYT and khesh(put) == KHESH_DANNYKH:
        return put
    with NamedTemporaryFile(dir=put.parent, delete=False) as fayl:
        vremennyy = Path(fayl.name)
        try:
            with urlopen(ISTOCHNIK, timeout=60) as otvet:
                fayl.write(otvet.read(KOLICHESTVO_BAYT + 1))
        except Exception:
            fayl.close()
            vremennyy.unlink(missing_ok=True)
            raise
    try:
        if vremennyy.stat().st_size != KOLICHESTVO_BAYT or khesh(vremennyy) != KHESH_DANNYKH:
            raise ValueError("Размер или SHA-256 скачанного CSV отличается от закреплённой версии.")
        vremennyy.replace(put)
    finally:
        vremennyy.unlink(missing_ok=True)
    return put


def versiya_koda() -> str:
    if not (KOREN / ".git").exists():
        return "archive"
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=KOREN, text=True, stderr=subprocess.DEVNULL).strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return "archive"


def razdelit_dannye(put: Path):
    metki_po_tekstu = {}
    spornye = set()
    soderzhanie = {}
    korotkie_po_tekstu = {}
    with put.open(encoding="utf-8-sig", newline="") as fayl:
        for stroka in csv.DictReader(fayl):
            kategoriya = (stroka["queue"] or "").strip()
            if (stroka["language"] or "").strip().lower() != "en" or kategoriya not in KATEGORII:
                continue
            tema = " ".join((stroka["subject"] or "").split())
            telo = " ".join((stroka["body"] or "").split())
            tekst = " ".join((tema + " " + telo).split())[:MAKS_TEKST].strip()
            if not tekst:
                continue
            klyuch = tekst.casefold()
            if klyuch in metki_po_tekstu and metki_po_tekstu[klyuch] != kategoriya:
                spornye.add(klyuch)
            metki_po_tekstu[klyuch] = kategoriya
            soderzhanie[klyuch] = tekst
            nachalo = re.sub(r"^(?:hello|hi|dear|greetings)[^,.!?]{0,50}[,.!]\s*", "", telo, flags=re.I)
            fraza = " ".join(nachalo.split()[:30])
            korotkie_po_tekstu[klyuch] = [tema] if len(tema.split()) >= 3 else []
            if fraza and fraza != tekst:
                korotkie_po_tekstu[klyuch].append(fraza)

    primery = [[soderzhanie[klyuch], metki_po_tekstu[klyuch]] for klyuch in sorted(metki_po_tekstu) if klyuch not in spornye]
    raspredelenie = Counter(kategoriya for _, kategoriya in primery)
    if set(raspredelenie) != set(KATEGORII):
        raise ValueError("В подготовленном наборе должны присутствовать все три очереди.")
    obuchenie, test = train_test_split(primery, test_size=0.20, random_state=RANDOM_STATE,
                                     stratify=[kategoriya for _, kategoriya in primery])
    return obuchenie, test, korotkie_po_tekstu, dict(raspredelenie), len(spornye)


def korotkie_zayavki(obuchenie, korotkie_po_tekstu):
    return [
        [fraza, kategoriya]
        for tekst, kategoriya in obuchenie
        for fraza in korotkie_po_tekstu[tekst.casefold()]
    ]


def podgotovit(katalog: Path, variant: str):
    put = poluchit_csv()
    puti_koda = [
        put_koda
        for papka in ("app", "pipeline", "dags", "scripts", "tests")
        for put_koda in (KOREN / papka).glob("*.py")
    ]
    puti_koda.extend((KOREN / "scripts").glob("*.sh"))
    puti_koda.extend(KOREN.glob("requirements*.txt"))
    puti_koda.extend(KOREN / imya for imya in ("Dockerfile", ".github/workflows/check.yml"))
    opisanie = {
        "variant": variant, "git_commit": versiya_koda(),
        "code_sha256": fingerprint({put_koda.relative_to(KOREN).as_posix(): khesh(put_koda) for put_koda in puti_koda}),
        "data_source": ISTOCHNIK, "data_revision": REVIZIYA_DANNYKH, "data_sha256": KHESH_DANNYKH,
        "eval_version": VERSIYA_EVAL, "eval_sha256": khesh(FAYL_EVAL),
        "preprocessing": VERSIYA_PODGOTOVKI, "seed": RANDOM_STATE,
        "python": platform.python_version(),
        "dependencies": {
            paket.metadata["Name"]: paket.version
            for paket in distributions()
        },
        "command": f"python -m pipeline run --variant {variant} --run-id {katalog.name}",
    }
    opisanie["fingerprint"] = fingerprint(opisanie)
    metadannye = katalog / "prepare.json"
    put_razbieniya = katalog / "split.json"
    if metadannye.exists():
        proshloe = chitat_json(metadannye)
        if proshloe["fingerprint"] != opisanie["fingerprint"]:
            raise ValueError("Входы изменились. Укажите новый --run-id.")
        proverit_razbienie(put_razbieniya, proshloe)
        return

    obuchenie, test, po_tekstu, raspredelenie, spornye = razdelit_dannye(put)
    korotkie = korotkie_zayavki(obuchenie, po_tekstu)
    pisat_json(put_razbieniya, {"train": obuchenie, "test": test, "train_short": korotkie})
    opisanie.update(train_rows=len(obuchenie), test_rows=len(test), class_counts=raspredelenie,
                    conflicting_duplicates=spornye, short_train_rows=len(korotkie),
                    split_sha256=khesh(put_razbieniya))
    pisat_json(metadannye, opisanie)


def proverit_razbienie(put: Path, opisanie: dict):
    if not put.is_file() or khesh(put) != opisanie.get("split_sha256"):
        raise ValueError("Подготовленное разбиение отсутствует или изменилось. Укажите новый --run-id.")


def sozdat_model(variant: str):
    korotkie_teksty = variant in ("previous", "candidate")
    ves_simvolov = 0.5 if variant == "candidate" else 0.0
    params = {
        "variant": variant, "ngram_range": (1, 2) if korotkie_teksty else (1, 1), "min_df": 2,
        "max_features": 30_000 if korotkie_teksty else 1_500,
        "sublinear_tf": korotkie_teksty,
        "short_input_weight": 2.0 if variant == "candidate" else float(korotkie_teksty),
        "char_weight": ves_simvolov,
        "classifier": "DummyClassifier" if variant == "degraded" else "LogisticRegression",
    }
    priznaki = TfidfVectorizer(ngram_range=params["ngram_range"], min_df=params["min_df"],
                              max_features=params["max_features"], sublinear_tf=params["sublinear_tf"])
    if ves_simvolov:
        params.update(char_ngram_range=(3, 5), char_min_df=3, char_max_features=40_000)
        simvoly = TfidfVectorizer(
            analyzer="char_wb", ngram_range=params["char_ngram_range"], min_df=params["char_min_df"],
            max_features=params["char_max_features"], sublinear_tf=True,
        )
        priznaki = FeatureUnion(
            [("words", priznaki), ("chars", simvoly)],
            transformer_weights={"words": 1.0, "chars": ves_simvolov},
        )
    if variant == "degraded":
        clf = DummyClassifier(strategy="most_frequent")
        params["strategy"] = "most_frequent"
    else:
        params.update(C=3.0 if korotkie_teksty else 1.0, max_iter=1000, random_state=RANDOM_STATE,
                      class_weight="balanced" if korotkie_teksty else None)
        clf = LogisticRegression(
            C=params["C"], max_iter=params["max_iter"], random_state=params["random_state"],
            class_weight=params["class_weight"],
        )
    return Pipeline([("tfidf", priznaki), ("classifier", clf)]), params


def obuchit_model(variant, obuchenie, korotkie):
    model, params = sozdat_model(variant)
    vesa = [1.0] * len(obuchenie)
    if params["short_input_weight"]:
        obuchenie = obuchenie + korotkie
        vesa.extend([params["short_input_weight"]] * len(korotkie))
    X_train, y_train = zip(*obuchenie)
    model.fit(X_train, y_train, classifier__sample_weight=vesa)
    return model, params, len(obuchenie)


def zapisat_mlflow():
    import mlflow
    katalog_raboty().mkdir(parents=True, exist_ok=True)
    adres = f"sqlite:///{(katalog_raboty() / 'mlflow.db').as_posix()}"
    mlflow.set_tracking_uri(adres)
    mlflow.set_registry_uri(adres)
    return mlflow


def ocenit_model(variant, vybor):
    X_test, y_test = zip(*vybor["test"])
    model, params, kolichestvo = obuchit_model(variant, vybor["train"], vybor["train_short"])
    y_pred = model.predict(X_test)

    otvety = []
    for stroka in FAYL_EVAL.read_text(encoding="utf-8").splitlines():
        sluchay = json.loads(stroka)
        try:
            zapros = Zapros(text=sluchay["text"])
        except ValidationError:
            status, kategoriya, uverennost = 422, None, None
        else:
            kategoriya, uverennost = predskazat(model, zapros.text)
            status = 200
        pravilno = status == sluchay["expected_status"] and kategoriya == sluchay["expected_queue"]
        otvety.append({**sluchay, "status": status, "prediction": kategoriya,
                       "confidence": uverennost, "correct": pravilno})

    validnye = [otvet for otvet in otvety if otvet["expected_status"] == 200]
    nevalidnye = [otvet for otvet in otvety if otvet["expected_status"] == 422]
    pogranichnye = [otvet for otvet in validnye if otvet["kind"] == "borderline"]
    if len(validnye) != 17 or len(pogranichnye) != 5:
        raise ValueError("Проверьте eval v1. Ожидается 17 валидных заявок, из них 5 пограничных.")
    otchet = {
        "variant": variant,
        "eval_correct": sum(otvet["correct"] for otvet in validnye), "eval_total": len(validnye),
        "eval_accuracy": sum(otvet["correct"] for otvet in validnye) / len(validnye),
        "borderline_accuracy": sum(otvet["correct"] for otvet in pogranichnye) / len(pogranichnye),
        "invalid_ok": sum(otvet["correct"] for otvet in nevalidnye), "invalid_total": len(nevalidnye),
        "test_accuracy": float(accuracy_score(y_test, y_pred)),
        "test_f1_macro": float(f1_score(y_test, y_pred, average="macro")),
        "confusion_labels": KATEGORII, "confusion_matrix": confusion_matrix(y_test, y_pred, labels=KATEGORII).tolist(),
        "fit_rows": kolichestvo, "model_params": params,
        "cases": otvety,
    }

    return model, otchet


def otsenit(katalog: Path):
    opisanie = chitat_json(katalog / "prepare.json")
    put_otcheta = katalog / "report.json"
    if khesh(FAYL_EVAL) != opisanie["eval_sha256"]:
        raise ValueError("Версия eval изменилась после prepare.")
    put_razbieniya = katalog / "split.json"
    proverit_razbienie(put_razbieniya, opisanie)
    put_modeli = katalog / "model.joblib"
    if put_otcheta.exists():
        otchet = chitat_json(put_otcheta)
        if otchet["fingerprint"] != opisanie["fingerprint"] or otchet["model_sha256"] != khesh(put_modeli):
            raise ValueError("Артефакты оценки изменились. Укажите новый --run-id.")
        return
    vybor = chitat_json(put_razbieniya)
    model, otchet = ocenit_model(opisanie["variant"], vybor)
    params = otchet["model_params"]
    joblib.dump(model, put_modeli, compress=3)
    otchet.update(fingerprint=opisanie["fingerprint"], model_sha256=khesh(put_modeli))

    mlflow = zapisat_mlflow()
    klient = mlflow.tracking.MlflowClient()
    eksperiment = klient.get_experiment_by_name(EKSPERIMENT)
    nomer_eksperimenta = eksperiment.experiment_id if eksperiment else klient.create_experiment(
        EKSPERIMENT, artifact_location=(katalog_raboty() / "mlflow_artifacts").as_uri()
    )
    tegi = {klyuch: str(opisanie[klyuch]) for klyuch in
            ("git_commit", "code_sha256", "data_sha256", "eval_sha256", "eval_version", "preprocessing", "fingerprint")}
    with mlflow.start_run(experiment_id=nomer_eksperimenta, run_name=opisanie["variant"], tags=tegi) as zapusk:
        otchet["run_id"] = zapusk.info.run_id
        otchet["experiment_id"] = nomer_eksperimenta
        mlflow.log_params({**params, "seed": RANDOM_STATE, "eval_threshold": POROG_TOCHNOSTI,
                           "fit_rows": otchet["fit_rows"], "command": opisanie["command"]})
        mlflow.log_metrics({klyuch: otchet[klyuch] for klyuch in
                            ("eval_accuracy", "borderline_accuracy", "invalid_ok", "test_accuracy", "test_f1_macro")})
        mlflow.log_artifact(str(katalog / "prepare.json"))
        mlflow.log_artifact(str(FAYL_EVAL))
        mlflow.log_dict(otchet, "evaluation.json")
        mlflow.sklearn.log_model(model, artifact_path="classifier",
                                 pip_requirements=[f"{imya}=={version(imya)}"
                                                   for imya in ("mlflow", "scikit-learn", "numpy", "scipy", "joblib")])
    pisat_json(put_otcheta, otchet)


def proverit(katalog: Path) -> bool:
    put_otcheta = katalog / "report.json"
    otchet = chitat_json(put_otcheta)
    reshenie = {
        "passed": propustit(otchet), "eval_threshold": POROG_TOCHNOSTI, "eval_accuracy": otchet["eval_accuracy"],
        "invalid_ok": otchet["invalid_ok"], "invalid_total": otchet["invalid_total"],
        "report_sha256": khesh(put_otcheta), "run_id": otchet["run_id"],
    }
    put = katalog / "gate.json"
    if not put.exists() or chitat_json(put) != reshenie:
        pisat_json(put, reshenie)
    print(json.dumps(reshenie, ensure_ascii=False))
    return reshenie["passed"]


def vypustit(katalog: Path):
    put_otcheta = katalog / "report.json"
    otchet = chitat_json(put_otcheta)
    reshenie = chitat_json(katalog / "gate.json")
    if not reshenie["passed"] or not propustit(otchet) or reshenie["report_sha256"] != khesh(put_otcheta):
        raise ValueError("Публикация заблокирована проверкой качества.")
    if otchet["model_sha256"] != khesh(katalog / "model.joblib"):
        raise ValueError("Контрольная сумма проверенной модели изменилась.")
    if (katalog / "publish.json").exists():
        return

    mlflow = zapisat_mlflow()
    klient = mlflow.tracking.MlflowClient()
    zapusk = otchet["run_id"]
    versii = klient.search_model_versions(f"name = '{IMYA_MODELI}'")
    sovpadeniya = [versiya for versiya in versii if versiya.run_id == zapusk]
    versiya = sovpadeniya[0] if sovpadeniya else mlflow.register_model(f"runs:/{zapusk}/classifier", IMYA_MODELI)
    vypuski = katalog_raboty() / "releases"
    reliz = vypuski / zapusk
    reliz.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(katalog / "model.joblib", reliz / "model.joblib")
    opisanie = {
        "model_version": zapusk, "registry_name": IMYA_MODELI, "registry_version": str(versiya.version),
        "model_sha256": otchet["model_sha256"], "variant": otchet["variant"], "eval_accuracy": otchet["eval_accuracy"],
        **{klyuch: znachenie for klyuch, znachenie in chitat_json(katalog / "prepare.json").items()
           if klyuch in ("git_commit", "data_sha256", "eval_sha256", "preprocessing")},
    }
    pisat_json(reliz / "release.json", opisanie)
    (reliz / "release.json").chmod(0o644)
    (reliz / "model.joblib").chmod(0o644)
    pisat_json(vypuski / "active.json", {"model_version": zapusk})
    (vypuski / "active.json").chmod(0o644)
    pisat_json(katalog / "publish.json", opisanie)
    print(json.dumps(opisanie, ensure_ascii=False))


def zapustit():
    from filelock import FileLock

    razbor_argumentov = argparse.ArgumentParser(description="Подготовка, оценка, проверка и выпуск маршрутизатора.")
    razbor_argumentov.add_argument("shag", choices=("run", "prepare", "evaluate", "validate", "publish"))
    razbor_argumentov.add_argument("--variant", choices=VARIANTY, default="candidate")
    razbor_argumentov.add_argument("--run-id", required=True)
    argumenty = razbor_argumentov.parse_args()
    imya = argumenty.run_id
    if not 1 <= len(imya) <= 64 or any(simvol not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for simvol in imya):
        razbor_argumentov.error("--run-id должен содержать от 1 до 64 символов a–z, 0–9, - или _.")

    rabota = katalog_raboty()
    rabota.mkdir(parents=True, exist_ok=True)
    katalog = rabota / "runs" / imya
    with FileLock(str(rabota / "pipeline.lock"), timeout=120):
        if argumenty.shag in ("run", "prepare"):
            podgotovit(katalog, argumenty.variant)
        else:
            opisanie = chitat_json(katalog / "prepare.json")
            if opisanie["variant"] != argumenty.variant:
                razbor_argumentov.error("--variant отличается от сохранённого варианта запуска.")
        if argumenty.shag in ("run", "evaluate"):
            otsenit(katalog)
        if argumenty.shag in ("run", "validate") and not proverit(katalog):
            raise SystemExit(2)
        if argumenty.shag in ("run", "publish"):
            vypustit(katalog)
    print(f"{imya} {argumenty.shag} OK")


if __name__ == "__main__":
    zapustit()
