import json
import os
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Annotated
from uuid import uuid4

import joblib
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints

MAKS_TEKST = 3000
POROG_UVERENNOSTI = 0.55
KATEGORII = ("Billing and Payments", "Returns and Exchanges", "Technical Support")


class Zapros(BaseModel):
    text: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=MAKS_TEKST)]


class Otvet(BaseModel):
    category: str
    confidence: float
    model_version: str
    request_id: str


class OtvetOshibki(BaseModel):
    error: str
    message: str
    request_id: str


def katalog_raboty() -> Path:
    return Path(os.getenv("ROUTER_RUNTIME", "runtime")).resolve()


def zagruzit_reliz():
    vypuski = katalog_raboty() / "releases"
    versiya = os.getenv("ROUTER_VERSION") or json.loads((vypuski / "active.json").read_text(encoding="utf-8"))["model_version"]
    if len(versiya) != 32 or any(simvol not in "0123456789abcdef" for simvol in versiya):
        raise ValueError("ROUTER_VERSION должен быть идентификатором выпущенного MLflow run.")
    katalog = vypuski / versiya
    opisanie = json.loads((katalog / "release.json").read_text(encoding="utf-8"))
    put_modeli = katalog / "model.joblib"
    if opisanie["model_version"] != versiya or sha256(put_modeli.read_bytes()).hexdigest() != opisanie["model_sha256"]:
        raise ValueError("Контрольная сумма выпуска не совпадает.")
    return joblib.load(put_modeli), opisanie


def predskazat(model, tekst: str) -> tuple[str, float]:
    y_proba = model.predict_proba([tekst])[0]
    nomer = y_proba.argmax()
    return str(model.classes_[nomer]), float(y_proba[nomer])


@asynccontextmanager
async def lifespan(prilozhenie: FastAPI):
    prilozhenie.state.model, prilozhenie.state.reliz = zagruzit_reliz()
    yield


prilozhenie = FastAPI(title="Маршрутизация обращений", version="1.1.1", lifespan=lifespan)


@prilozhenie.middleware("http")
async def zapisat_zapros(zapros: Request, dalshe):
    nachalo = perf_counter()
    zapros.state.identifikator = uuid4().hex
    status = 500
    try:
        otvet = await dalshe(zapros)
        status = otvet.status_code
        otvet.headers["X-Request-ID"] = zapros.state.identifikator
        return otvet
    finally:
        sostoyanie = zapros.app.state
        zapis = {
            "event": "http",
            "request_id": zapros.state.identifikator,
            "route": zapros.scope["route"].path if "route" in zapros.scope else "unknown",
            "status": status,
            "latency_ms": round((perf_counter() - nachalo) * 1000, 3),
            "model_version": sostoyanie.reliz["model_version"],
            "input_chars": getattr(zapros.state, "dlina", None),
            "inference_ms": getattr(zapros.state, "vremya_modeli", None),
            "category": getattr(zapros.state, "kategoriya", None),
            "confidence": getattr(zapros.state, "uverennost", None),
        }
        print(json.dumps(zapis), flush=True)


@prilozhenie.exception_handler(RequestValidationError)
async def oshibka_vvoda(zapros: Request, oshibka: RequestValidationError):
    otvet = OtvetOshibki(
        error="invalid_input",
        message=f"Передайте непустое текстовое поле text до {MAKS_TEKST} символов.",
        request_id=zapros.state.identifikator,
    )
    return JSONResponse(status_code=422, content=otvet.model_dump())


@prilozhenie.get("/health")
def health():
    return {"status": "ok"}


@prilozhenie.get("/version")
def versiya(zapros: Request):
    return zapros.app.state.reliz


@prilozhenie.post(
    "/predict",
    response_model=Otvet,
    responses={422: {"model": OtvetOshibki, "description": "Некорректный ввод"}},
)
def marshrut(dannye: Zapros, zapros: Request):
    zapros.state.dlina = len(dannye.text)
    nachalo = perf_counter()
    kategoriya, uverennost = predskazat(zapros.app.state.model, dannye.text)
    zapros.state.vremya_modeli = round((perf_counter() - nachalo) * 1000, 3)
    zapros.state.kategoriya = kategoriya
    zapros.state.uverennost = round(uverennost, 4)
    return Otvet(category=kategoriya, confidence=zapros.state.uverennost,
                 model_version=zapros.app.state.reliz["model_version"], request_id=zapros.state.identifikator)
