import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app import main
from pipeline import __main__ as pipeline
from pipeline.pravila import pisat_json, propustit


class Podmena:
    classes_ = np.array(["Billing and Payments", "Technical Support"])

    def __init__(self):
        self.vyzovy = 0

    def predict_proba(self, X):
        self.vyzovy += 1
        return np.array([[0.8, 0.2]])



class TestServis(unittest.TestCase):
    def setUp(self):
        self.model = Podmena()
        self.log = self.enterContext(redirect_stdout(StringIO()))
        reliz = (self.model, {"model_version": "test-version"})
        self.enterContext(patch.object(main, "zagruzit_reliz", return_value=reliz))
        self.klient = self.enterContext(TestClient(main.prilozhenie))

    def test_health_i_versiya(self):
        self.assertEqual(self.klient.get("/health").json(), {"status": "ok"})
        self.assertEqual(self.klient.get("/version").json()["model_version"], "test-version")

    def test_prognoz_i_log(self):
        tekst = "Please check invoice PRIVATE_MARKER"
        otvet = self.klient.post("/predict", json={"text": tekst})
        dannye = otvet.json()
        self.assertEqual(otvet.status_code, 200)
        self.assertEqual(dannye["category"], "Billing and Payments")
        self.assertEqual(dannye["confidence"], 0.8)
        self.assertEqual(dannye["model_version"], "test-version")
        self.assertEqual(dannye["request_id"], otvet.headers["X-Request-ID"])
        self.assertEqual(self.model.vyzovy, 1)
        self.assertNotIn("PRIVATE_MARKER", self.log.getvalue())
        zapis = json.loads(self.log.getvalue().splitlines()[-1])
        self.assertEqual(zapis["request_id"], dannye["request_id"])
        self.assertEqual(zapis["input_chars"], len(tekst))
        self.assertGreaterEqual(zapis["latency_ms"], 0)

    def proverit_otkaz(self, dannye):
        otvet = self.klient.post("/predict", json=dannye)
        self.assertEqual(otvet.status_code, 422)
        self.assertEqual(otvet.json()["error"], "invalid_input")
        self.assertEqual(otvet.json()["request_id"], otvet.headers["X-Request-ID"])
        self.assertEqual(self.model.vyzovy, 0)

    def test_net_polya(self):
        self.proverit_otkaz({})

    def test_pusto(self):
        self.proverit_otkaz({"text": ""})

    def test_probely(self):
        self.proverit_otkaz({"text": "   "})

    def test_chislo(self):
        self.proverit_otkaz({"text": 42})

    def test_spisok(self):
        self.proverit_otkaz({"text": ["invoice"]})

    def test_dlinnyy_tekst(self):
        self.proverit_otkaz({"text": "<script>" * 500})
        self.proverit_otkaz({"text": "a" * (main.MAKS_TEKST + 1)})

    def test_rovno_na_granitse(self):
        otvet = self.klient.post("/predict", json={"text": "a" * main.MAKS_TEKST})
        self.assertEqual(otvet.status_code, 200)
        self.assertEqual(self.model.vyzovy, 1)

    def test_openapi_422(self):
        openapi = self.klient.get("/openapi.json").json()
        otvety = openapi["paths"]["/predict"]["post"]["responses"]
        skhema = otvety["422"]["content"]["application/json"]["schema"]
        self.assertEqual(skhema["$ref"], "#/components/schemas/OtvetOshibki")
        otvet = self.klient.post("/predict", json={"text": ""})
        self.assertEqual(otvet.status_code, 422)
        polya = openapi["components"]["schemas"]["OtvetOshibki"]["required"]
        self.assertEqual(set(polya), set(otvet.json()))
        self.assertEqual(set(polya), {"error", "message", "request_id"})


class TestPipeline(unittest.TestCase):
    def test_porog_i_zapret_publikatsii(self):
        otchet = {"eval_accuracy": 0.75, "invalid_ok": 3, "invalid_total": 3, "run_id": "test"}
        self.assertTrue(propustit(otchet))
        self.assertFalse(propustit({**otchet, "invalid_ok": 2}))
        self.assertFalse(propustit({**otchet, "invalid_ok": 0, "invalid_total": 0}))
        with TemporaryDirectory() as papka:
            put = Path(papka)
            pisat_json(put / "report.json", {**otchet, "eval_accuracy": 0.74})
            self.assertFalse(pipeline.proverit(put))
            with self.assertRaisesRegex(ValueError, "заблокирована"):
                pipeline.vypustit(put)
            self.assertFalse((put / "publish.json").exists())

    def test_bez_git(self):
        with TemporaryDirectory() as papka, patch.object(pipeline, "KOREN", Path(papka)):
            self.assertEqual(pipeline.versiya_koda(), "archive")

    def test_korotkie_tolko_iz_train(self):
        po_tekstu = {"first": ["Invoice"], "second": ["Crash"]}
        train = [["First", "Billing and Payments"]]
        self.assertEqual(pipeline.korotkie_zayavki(train, po_tekstu), [["Invoice", "Billing and Payments"]])
