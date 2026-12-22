"""Voce di Nina: trascrizione di quello che sente e sintesi di quello che dice (ElevenLabs)."""
import subprocess
import time
import warnings
from datetime import datetime

from elevenlabs import VoiceSettings
from elevenlabs.client import ElevenLabs

import bacheca
from config import (ALTOPARLANTE, DATI, ELEVENLABS_API_KEY, FREQUENZA_CASSA, MODELLO_TRASCRIZIONE,
                    MODELLO_VOCE, NOME_NONNA, OPZIONI_APLAY, VELOCITA_VOCE, VOCE_ID, VOCE_INTERA,
                    VOLUME_NOTTE)

with warnings.catch_warnings():  # audioop c'è fino a Python 3.12 (sul Raspberry c'è la 3.11)
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

FREQUENZA_VOCE = 22050
_client = None
primo_suono = 0.0  # quando è partito il primo pezzo dell'ultima frase suonata (per misurare la latenza)


def _elevenlabs() -> ElevenLabs:
    global _client
    if _client is None:
        if not ELEVENLABS_API_KEY:
            raise RuntimeError("Manca ELEVENLABS_API_KEY nel file .env")
        _client = ElevenLabs(api_key=ELEVENLABS_API_KEY, timeout=20)
    return _client


def trascrivi(pcm: bytes) -> str:
    """Da audio PCM 16 kHz mono a testo italiano."""
    risposta = _elevenlabs().speech_to_text.convert(
        model_id=MODELLO_TRASCRIZIONE,
        file=("frase.pcm", pcm),
        file_format="pcm_s16le_16",
        language_code="it",
        tag_audio_events=False,
    )
    return (getattr(risposta, "text", "") or "").strip()


def parla(testo: str) -> None:
    """Legge il testo ad alta voce, iniziando a suonare mentre l'audio arriva (o dopo, con NINA_VOCE_INTERA=1)."""
    pezzi = _sintetizza(testo)
    if VOCE_INTERA:
        pezzi = [b"".join(p for p in pezzi if p)]
    suona(pezzi, FREQUENZA_VOCE)


def _sintetizza(testo: str):
    if not VOCE_ID:
        raise RuntimeError("Manca NINA_VOCE_ID nel file .env (l'ID della voce scelta su ElevenLabs)")
    extra = {} if "multilingual_v2" in MODELLO_VOCE else {"language_code": "it"}
    audio = _elevenlabs().text_to_speech.stream(
        voice_id=VOCE_ID,
        text=testo,
        model_id=MODELLO_VOCE,
        output_format=f"pcm_{FREQUENZA_VOCE}",
        voice_settings=VoiceSettings(stability=0.6, similarity_boost=0.75, speed=VELOCITA_VOCE),
        **extra,
    )
    return audio


def suona(pezzi, frequenza: int, adesso: datetime | None = None) -> None:
    """Suona audio grezzo mono a 16 bit, a pezzi, con le opzioni del .env (per esempio per il Bluetooth).

    Di notte abbassa il volume di tutto: voce, canzone e frase di riserva.
    """
    global primo_suono
    primo_suono = 0.0
    canali = 1
    if bacheca.e_notte(adesso):
        pezzi = _abbassa(pezzi, VOLUME_NOTTE)
    if FREQUENZA_CASSA:
        pezzi, frequenza, canali = _nel_formato_della_cassa(pezzi, frequenza), FREQUENZA_CASSA, 2
    lettore = subprocess.Popen(
        ["aplay", "-q", "-D", ALTOPARLANTE, *OPZIONI_APLAY,
         "-f", "S16_LE", "-r", str(frequenza), "-c", str(canali), "-t", "raw"],
        stdin=subprocess.PIPE,
    )
    try:
        for pezzo in pezzi:
            if pezzo:
                primo_suono = primo_suono or time.monotonic()
                lettore.stdin.write(pezzo)
    finally:
        try:
            lettore.stdin.close()
        except BrokenPipeError:  # aplay già chiuso: l'errore vero è già partito dal write
            pass
        lettore.wait()


def _campioni_interi(pezzi):
    """Dalla rete può arrivare mezzo campione: lo unisce al pezzo dopo."""
    resto = b""
    for pezzo in pezzi:
        pezzo = resto + (pezzo or b"")
        intero = len(pezzo) - len(pezzo) % 2
        pezzo, resto = pezzo[:intero], pezzo[intero:]
        if pezzo:
            yield pezzo


def _abbassa(pezzi, volume: float):
    for pezzo in _campioni_interi(pezzi):
        yield audioop.mul(pezzo, 2, volume)


def _nel_formato_della_cassa(pezzi, frequenza: int):
    """Da mono a `frequenza` a stereo a FREQUENZA_CASSA, un pezzo alla volta."""
    stato = None
    for pezzo in _campioni_interi(pezzi):
        if frequenza != FREQUENZA_CASSA:
            pezzo, stato = audioop.ratecv(pezzo, 2, 1, frequenza, FREQUENZA_CASSA, stato)
        yield audioop.tostereo(pezzo, 2, 1, 1)


# --- Frase di riserva, per quando manca internet -------------------------------------------
# Si prepara all'avvio, quando la rete c'è, e si suona in locale quando non c'è.

FRASE_DI_RISERVA = f"Sono Nina, sono qui con te, {NOME_NONNA}."
_RISERVA = DATI / f"frase_di_riserva_{NOME_NONNA.lower()}.pcm"


def prepara_riserva() -> None:
    if not _RISERVA.exists():
        DATI.mkdir(exist_ok=True)
        _RISERVA.write_bytes(b"".join(p for p in _sintetizza(FRASE_DI_RISERVA) if p))


def parla_di_riserva() -> bool:
    """Suona la frase di riserva senza rete. Restituisce False se non è mai stata preparata."""
    if not _RISERVA.exists():
        return False
    suona([_RISERVA.read_bytes()], FREQUENZA_VOCE)
    return True
