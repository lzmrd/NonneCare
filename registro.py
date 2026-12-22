"""Registro della radio: ogni evento in una riga, legata alla precedente con un hash.

È la base della "scatola nera": se qualcuno modifica o cancella una riga, la catena
degli hash non torna più. Il sigillo giornaliero sulla blockchain si aggiunge dopo.
"""
import fcntl
import hashlib
import json
import os
from datetime import datetime

from config import DATI

FILE = DATI / "registro.jsonl"
PRIMO_HASH = "0" * 64


def _hash(testo: str) -> str:
    return hashlib.sha256(testo.encode("utf-8")).hexdigest()


def _ultimo_hash(f) -> str:
    """L'hash dell'ultima riga, letta dal fondo del file.

    Se la corrente è mancata mentre si scriveva, l'ultima riga è a metà (senza a capo): si toglie,
    altrimenti la radio non riuscirebbe più ad annotare niente.
    """
    fine = inizio = f.seek(0, os.SEEK_END)
    coda = b""
    while inizio and coda.count(b"\n") < 2:
        passo = min(8192, inizio)
        inizio -= passo
        f.seek(inizio)
        coda = f.read(passo) + coda
    intere, _, a_meta = coda.rpartition(b"\n")
    if a_meta:
        f.truncate(fine - len(a_meta))
    ultima = intere.rpartition(b"\n")[2]
    return json.loads(ultima)["hash"] if ultima else PRIMO_HASH


def annota(tipo: str, **dati) -> dict:
    """Aggiunge un evento al registro e restituisce la riga scritta.

    La radio e il bot della famiglia sono due programmi che scrivono qui: uno alla volta, e ognuno
    rilegge l'ultima riga, che può essere dell'altro.
    """
    DATI.mkdir(exist_ok=True)
    with FILE.open("a+b") as f:
        fcntl.flock(f, fcntl.LOCK_EX)  # si libera da solo alla chiusura del file
        voce = {"ora": datetime.now().isoformat(timespec="seconds"), "tipo": tipo, **dati,
                "precedente": _ultimo_hash(f)}
        voce["hash"] = _hash(json.dumps(voce, ensure_ascii=False, sort_keys=True))
        f.write((json.dumps(voce, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
    return voce


def verifica() -> tuple[bool, str]:
    """Ricalcola tutta la catena. Restituisce (integro, spiegazione)."""
    if not FILE.exists():
        return True, "Registro vuoto."
    precedente = PRIMO_HASH
    with FILE.open(encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_SH)  # aspetta che l'altro programma finisca la sua riga
        for numero, riga in enumerate(f, 1):
            if not riga.strip():
                continue
            voce = json.loads(riga)
            atteso = voce.pop("hash")
            if voce.get("precedente") != precedente:
                return False, f"Riga {numero}: manca o è stata spostata una riga prima di questa."
            if _hash(json.dumps(voce, ensure_ascii=False, sort_keys=True)) != atteso:
                return False, f"Riga {numero}: il contenuto è stato modificato."
            precedente = atteso
    return True, f"Registro integro, ultimo hash {precedente[:12]}…"


if __name__ == "__main__":
    print(verifica()[1])
