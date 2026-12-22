"""Frasi della nonna rimaste senza risposta e avvisi non partiti o non visti: niente va perso.

Se cade internet mentre lei dice "sono caduta", la famiglia deve saperlo comunque appena si può.
Ogni voce è un file in dati/in_sospeso/ (così resta anche se la radio si riavvia) e si cancella
quando il messaggio è partito. Un filo a parte riprova ogni 30 secondi, mentre la radio ascolta.

Un avviso partito può restare non visto, se di notte nessuno sente il telefono: si ripete ogni
5 minuti, per un'ora al massimo, finché un familiare scrive qualcosa al bot (famiglia.py).
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta

import avvisi
import registro
from config import DATI, NOME_NONNA

CARTELLA_SOSPESI = DATI / "in_sospeso"
MASSIMO_FILE = 200                       # circa 130 MB di audio al massimo
SCADENZA_AUDIO = timedelta(hours=24)
PAUSA_NON_CAPISCO = timedelta(hours=1)
LUNGHEZZA_MASSIMA = 3500                 # Telegram accetta 4096 caratteri
SECONDI_TRA_PROVE = 30
AVVISO_APERTO = DATI / "avviso_aperto.json"  # avvisi che nessuno ha ancora visto; la data del file è l'ultimo invio
RIPETI_OGNI = timedelta(minutes=5)
RIPETI_PER = timedelta(hours=1)
_SEGNO_AVVISO = "⚠️ "
_FORMATO = "%Y%m%d-%H%M%S-%f"
_ultimo_non_capisco: datetime | None = None


def _scrivi(contenuto: bytes, estensione: str, quando: datetime | None = None) -> None:
    CARTELLA_SOSPESI.mkdir(parents=True, exist_ok=True)
    file = sorted(CARTELLA_SOSPESI.glob("*.pcm"))
    for vecchio in file[:max(0, len(file) - MASSIMO_FILE + 1)]:
        vecchio.unlink(missing_ok=True)
    percorso = CARTELLA_SOSPESI / f"{quando or datetime.now():{_FORMATO}}{estensione}"
    provvisorio = percorso.with_suffix(".tmp")
    provvisorio.write_bytes(contenuto)
    os.replace(provvisorio, percorso)  # chi legge non vede mai un file a metà


def aggiungi_detto(testo: str, quando: datetime | None = None) -> None:
    """Parole di lei a cui Nina non è riuscita a rispondere."""
    _scrivi(f"«{testo[:1000]}»".encode(), ".txt", quando)


def aggiungi_avviso(motivo: str) -> None:
    """Un avviso che Telegram non ha accettato."""
    _scrivi(f"{_SEGNO_AVVISO}{motivo[:1000]}".encode(), ".txt")


def aggiungi_audio(pcm: bytes, quando: datetime | None = None) -> None:
    """Una frase che non è stato possibile trascrivere."""
    _scrivi(pcm, ".pcm", quando)


def _quando(percorso) -> datetime:
    return datetime.strptime(percorso.stem, _FORMATO)


def _trascrivi_audio(trascrivi) -> None:
    """Trasforma gli audio in testo; si ferma al primo errore e avvisa che Nina non capisce."""
    global _ultimo_non_capisco
    for percorso in sorted(CARTELLA_SOSPESI.glob("*.pcm")):
        quando = _quando(percorso)
        if datetime.now() - quando > SCADENZA_AUDIO:
            percorso.unlink(missing_ok=True)
            continue
        try:
            testo = trascrivi(percorso.read_bytes())
        except FileNotFoundError:
            continue  # tolto intanto per fare posto
        except Exception:
            adesso = datetime.now()
            if _ultimo_non_capisco is None or adesso - _ultimo_non_capisco > PAUSA_NON_CAPISCO:
                if avvisi.invia(f"⚠️ Alle {quando:%H:%M} la radio ha sentito parlare, ma Nina non riesce a capire "
                                f"le parole (trascrizione non disponibile). Meglio sentire {NOME_NONNA}."):
                    _ultimo_non_capisco = adesso
            return
        if len(testo) >= 2:
            aggiungi_detto(testo, quando)
        percorso.unlink(missing_ok=True)


def manda(trascrivi) -> None:
    """Prova a mandare ai figli tutto quello che è in sospeso."""
    if not CARTELLA_SOSPESI.exists():
        return
    _trascrivi_audio(trascrivi)
    voci = [(p, f"{_quando(p):%H:%M} {p.read_text(encoding='utf-8')}")
            for p in sorted(CARTELLA_SOSPESI.glob("*.txt"))]
    while voci:
        gruppo = [voci.pop(0)]
        while voci and sum(len(r) + 1 for _, r in gruppo) + len(voci[0][1]) < LUNGHEZZA_MASSIMA:
            gruppo.append(voci.pop(0))
        testo = (f"⚠️ Nina non ha potuto rispondere a queste parole, o non ve le aveva potute mandare. "
                 f"Controllate che {NOME_NONNA} stia bene.\n" + "\n".join(r for _, r in gruppo))
        if not avvisi.invia(testo):
            return
        for percorso, _ in gruppo:
            contenuto = percorso.read_text(encoding="utf-8")
            if contenuto.startswith(_SEGNO_AVVISO):
                apri_avviso(contenuto.removeprefix(_SEGNO_AVVISO), _quando(percorso))
            percorso.unlink(missing_ok=True)


def _avviso_aperto() -> tuple[dict, datetime] | None:
    """L'avviso ancora da vedere e l'ora dell'ultimo invio."""
    try:
        return (json.loads(AVVISO_APERTO.read_text(encoding="utf-8")),
                datetime.fromtimestamp(AVVISO_APERTO.stat().st_mtime))
    except (FileNotFoundError, ValueError):
        return None


def apri_avviso(motivo: str, quando: datetime | None = None) -> None:
    """Da adesso l'avviso si ripete finché un familiare non lo vede. Se ce n'è già uno aperto si uniscono."""
    adesso = datetime.now()
    aperto = _avviso_aperto()
    righe = aperto[0]["righe"] if aperto else []
    riga = f"{quando or adesso:%H:%M} {motivo[:500]}"
    if riga not in righe:
        righe = (righe + [riga])[-5:]
    DATI.mkdir(exist_ok=True)
    provvisorio = AVVISO_APERTO.with_suffix(".tmp")
    provvisorio.write_text(json.dumps({"ora": adesso.isoformat(timespec="seconds"), "righe": righe},
                                      ensure_ascii=False), encoding="utf-8")
    os.replace(provvisorio, AVVISO_APERTO)


def avviso_visto(quando: datetime) -> list[str]:
    """Un familiare ha scritto al bot: l'avviso non si ripete più. Restituisce le righe dell'avviso chiuso."""
    aperto = _avviso_aperto()
    if not aperto or quando < datetime.fromisoformat(aperto[0]["ora"]):  # scritto prima dell'avviso
        return []
    AVVISO_APERTO.unlink(missing_ok=True)
    return aperto[0]["righe"]


def ripeti_avviso(adesso: datetime | None = None) -> None:
    """Se nessun familiare ha ancora visto l'avviso, lo rimanda."""
    adesso = adesso or datetime.now()
    aperto = _avviso_aperto()
    if not aperto:
        return
    avviso, ultimo_invio = aperto
    if adesso - datetime.fromisoformat(avviso["ora"]) > RIPETI_PER:
        AVVISO_APERTO.unlink(missing_ok=True)
        return
    if adesso - ultimo_invio < RIPETI_OGNI:
        return
    partiti = avvisi.invia("⚠️ RIPETO, nessuno ha ancora risposto:\n" + "\n".join(avviso["righe"])
                           + f"\nPassate da {NOME_NONNA} o chiamatela. Per fermarmi scrivete qui qualcosa.")
    if not partiti:
        return
    try:
        os.utime(AVVISO_APERTO, (adesso.timestamp(), adesso.timestamp()))
    except FileNotFoundError:
        pass  # visto proprio adesso: resta chiuso
    registro.annota("avviso_ripetuto", avviso=avviso["righe"], familiari_avvisati=partiti)


def avvia(trascrivi) -> None:
    """Riprova in un filo a parte, così la radio continua ad ascoltare."""
    def giro():
        while True:
            try:
                manda(trascrivi)
            except Exception as errore:
                print(f"⚠️  frasi in sospeso non mandate: {errore}")
            try:
                ripeti_avviso()
            except Exception as errore:
                print(f"⚠️  avviso non ripetuto: {errore}")
            time.sleep(SECONDI_TRA_PROVE)
    threading.Thread(target=giro, daemon=True, name="sospesi").start()
