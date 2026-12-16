"""Сравнение фиксированных настроек на валидации и проверка итоговых моделей."""

import platform
from importlib.metadata import version

from sklearn.metrics import f1_score
from sklearn.model_selection import train_test_split

from app.main import katalog_raboty, predskazat
from pipeline.__main__ import FAYL_EVAL, KHESH_DANNYKH, korotkie_zayavki, obuchit_model
from pipeline.__main__ import ocenit_model, poluchit_csv, razdelit_dannye
from pipeline.pravila import RANDOM_STATE, VARIANTY, khesh, pisat_json, propustit


def sravnit():
    train, test, po_tekstu, _, _ = razdelit_dannye(poluchit_csv())
    train_chast, val = train_test_split(train, test_size=0.2, random_state=101, stratify=[y for _, y in train])
    korotkie = korotkie_zayavki(train_chast, po_tekstu)
    X_val, y_val = zip(*val)
    otchet = {
        "python": platform.python_version(),
        "packages": {imya: version(imya) for imya in ("scikit-learn", "numpy", "scipy")},
        "data_sha256": KHESH_DANNYKH,
        "eval_sha256": khesh(FAYL_EVAL),
        "seed": RANDOM_STATE, "validation_seed": 101,
        "train_rows": len(train), "test_rows": len(test),
        "inner_train_rows": len(train_chast), "validation_rows": len(val),
        "validation_macro_f1": {}, "results": {}, "error_checks": [],
    }
    for variant in ("baseline", "previous", "candidate"):
        model, _, _ = obuchit_model(variant, train_chast, korotkie)
        y_pred = model.predict(X_val)
        f1 = float(f1_score(y_val, y_pred, average="macro"))
        otchet["validation_macro_f1"][variant] = f1
        print(f"{variant}  validation macro-F1 = {f1:.4f}", flush=True)

    vybor = {"train": train, "test": test, "train_short": korotkie_zayavki(train, po_tekstu)}
    for variant in VARIANTY:
        model, rezultat = ocenit_model(variant, vybor)
        rezultat["passed"] = propustit(rezultat)
        otchet["results"][variant] = rezultat

        for primer in rezultat["cases"]:
            if (variant, primer["id"]) == ("previous", "B04"):
                fraza = "I can still turn it on, but "
            elif (variant, primer["id"]) == ("candidate", "B05"):
                fraza = "No payment went through. "
            else:
                continue
            tekst = primer["text"].replace(fraza, "")
            prognoz, uverennost = predskazat(model, tekst)
            otchet["error_checks"].append({
                "variant": variant, "id": primer["id"], "removed": fraza, "text": tekst,
                "prediction": prognoz, "confidence": uverennost,
            })
        print(f"{variant}  eval = {rezultat['eval_correct']}/{rezultat['eval_total']}  test macro-F1 = {rezultat['test_f1_macro']:.4f}", flush=True)

    put = katalog_raboty() / "sravnenie.json"
    pisat_json(put, otchet)
    print(put)


if __name__ == "__main__":
    sravnit()
