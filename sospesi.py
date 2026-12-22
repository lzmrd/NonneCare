"""Frasi della nonna rimaste senza risposta e avvisi non partiti: si conservano e si mandano ai figli.

Se cade internet mentre lei dice "sono caduta", la famiglia deve saperlo comunque appena si può.
Ogni voce è un file in dati/in_sospeso/ (così resta anche se la radio si riavvia) e si cancella
quando il messaggio è partito. Un filo a parte riprova ogni 30 secondi, mentre la radio ascolta.
"""
import os
import threading
import time
from datetime import datetime, timedelta

import avvisi
from config import DATI, NOME_NONNA

CARTELLA_SOSPESI = DATI / "in_sospeso"
MASSIMO_FILE = 200                       # circa 130 MB di audio al massimo
SCADENZA_AUDIO = timedelta(hours=24)
PAUSA_NON_CAPISCO = timedelta(hours=1)
LUNGHEZZA_MASSIMA = 3500                 # Telegram accetta 4096 caratteri
SECONDI_TRA_PROVE = 30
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
    _scrivi(f"⚠️ {motivo[:1000]}".encode(), ".txt")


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
        testo = (f"⚠️ La radio ha avuto un problema di collegamento e questo non vi era arrivato. "
                 f"Controllate che {NOME_NONNA} stia bene.\n" + "\n".join(r for _, r in gruppo))
        if not avvisi.invia(testo):
            return
        for percorso, _ in gruppo:
            percorso.unlink(missing_ok=True)


def avvia(trascrivi) -> None:
    """Riprova in un filo a parte, così la radio continua ad ascoltare."""
    def giro():
        while True:
            try:
                manda(trascrivi)
            except Exception as errore:
                print(f"⚠️  frasi in sospeso non mandate: {errore}")
            time.sleep(SECONDI_TRA_PROVE)
    threading.Thread(target=giro, daemon=True, name="sospesi").start()
