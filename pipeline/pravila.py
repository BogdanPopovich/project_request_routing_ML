import json
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

POROG_TOCHNOSTI = 0.75
N_INVALID = 3
RANDOM_STATE = 42
VERSIYA_PODGOTOVKI = "en-three-queues-v2"
VERSIYA_EVAL = "v1"
VARIANTY = ("baseline", "previous", "candidate", "degraded")


def khesh(put: Path) -> str:
    with put.open("rb") as fayl:
        return file_digest(fayl, "sha256").hexdigest()


def chitat_json(put: Path):
    return json.loads(put.read_text(encoding="utf-8"))


def pisat_json(put: Path, dannye):
    put.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=put.parent, delete=False) as fayl:
        vremennyy = Path(fayl.name)
        try:
            json.dump(dannye, fayl, ensure_ascii=False, indent=2)
            fayl.write("\n")
        except Exception:
            fayl.close()
            vremennyy.unlink(missing_ok=True)
            raise
    try:
        vremennyy.replace(put)
    finally:
        vremennyy.unlink(missing_ok=True)


def fingerprint(dannye) -> str:
    return sha256(json.dumps(dannye, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def propustit(otchet: dict) -> bool:
    return (
        otchet["eval_accuracy"] >= POROG_TOCHNOSTI
        and otchet["invalid_ok"] == otchet["invalid_total"] == N_INVALID
    )
