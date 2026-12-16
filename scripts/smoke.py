import argparse
import json
from time import sleep

import httpx

razbor_argumentov = argparse.ArgumentParser()
razbor_argumentov.add_argument("adres")
razbor_argumentov.add_argument("versiya")
argumenty = razbor_argumentov.parse_args()

lokalnyy = httpx.URL(argumenty.adres).host in ("127.0.0.1", "localhost", "::1")
with httpx.Client(base_url=argumenty.adres, timeout=5.0, trust_env=not lokalnyy) as klient:
    for popytka in range(45):
        try:
            health = klient.get("/health")
            if health.status_code == 200:
                break
        except httpx.TransportError:
            pass
        sleep(1)
    else:
        raise RuntimeError("Контейнер не ответил на GET /health.")

    reliz = klient.get("/version").raise_for_status().json()
    assert health.json() == {"status": "ok"}
    assert reliz["model_version"] == argumenty.versiya

    otvety = []
    primery = (
        ("I was charged twice for my monthly subscription. Please correct my invoice.", "Billing and Payments"),
        ("I need a return label to send back the jacket that does not fit.", "Returns and Exchanges"),
        ("My application crashes on startup with an error code.", "Technical Support"),
        ("  ", None),
    )
    for tekst, etalon in primery:
        otvet = klient.post("/predict", json={"text": tekst})
        dannye = otvet.json()
        assert dannye["request_id"] == otvet.headers["X-Request-ID"]
        if etalon is None:
            assert otvet.status_code == 422 and dannye["error"] == "invalid_input"
        else:
            assert otvet.status_code == 200 and dannye["model_version"] == argumenty.versiya
            assert dannye["category"] == etalon, f"Ожидалась очередь {etalon}, получена {dannye['category']}."
            assert 0.0 <= dannye["confidence"] <= 1.0
        otvety.append({"expected_queue": etalon, "http_status": otvet.status_code, **dannye})

print(json.dumps({"health": health.json(), "release": reliz, "predictions": otvety}, ensure_ascii=False, indent=2))
