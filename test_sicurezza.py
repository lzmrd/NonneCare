"""Test senza rete: messaggi della famiglia di notte e frasi rimaste senza risposta.

    python -m unittest test_sicurezza
"""
import array
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import config

config.DATI = Path(tempfile.mkdtemp(prefix="test_nina_"))  # prima di importare gli altri moduli

import bacheca  # noqa: E402
import famiglia  # noqa: E402
import main  # noqa: E402
import nina  # noqa: E402
import sospesi  # noqa: E402
import strumenti  # noqa: E402
import voce  # noqa: E402

NOTTE = datetime(2026, 12, 25, 23, 30)
GIORNO = datetime(2026, 12, 25, 10, 0)


def senza_rete(*_):
    raise ConnectionError("rete assente")


class Base(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(config.DATI, ignore_errors=True)
        config.DATI.mkdir()
        sospesi._ultimo_non_capisco = None
        self.inviati = []
        self.telegram = True
        for obiettivo, valore in ((("avvisi.invia"), self._invia), ("builtins.print", lambda *a, **k: None)):
            p = mock.patch(obiettivo, valore)
            p.start()
            self.addCleanup(p.stop)

    def _invia(self, testo):
        if self.telegram:
            self.inviati.append(testo)
        return int(self.telegram)


class MessaggiDiNotte(Base):
    def setUp(self):
        super().setUp()
        with mock.patch("anthropic.Anthropic"):
            self.nina = nina.Nina()
        self.nina._turno = lambda contenuto: "Sono qui."
        self.letti = []
        bacheca.aggiungi_annuncio("Marco passa domani", "Marco")

    def test_di_notte_se_dorme_il_messaggio_aspetta_il_mattino(self):
        main.leggi_annunci(self.nina, self.letti.append, NOTTE)
        self.assertEqual(self.letti, [])
        main.leggi_annunci(self.nina, self.letti.append, GIORNO)
        self.assertEqual(len(self.letti), 1)

    def test_di_notte_se_ha_appena_parlato_lo_legge_subito(self):
        self.nina.rispondi("Dove sono?")
        main.leggi_annunci(self.nina, self.letti.append, NOTTE)
        self.assertEqual(len(self.letti), 1)

    def test_il_promemoria_di_nina_non_vuol_dire_che_lei_e_sveglia(self):
        self.nina.parla_per_prima("pillola")
        main.leggi_annunci(self.nina, self.letti.append, NOTTE)
        self.assertEqual(self.letti, [])

    def test_confini_della_notte(self):
        attesi = {(21, 59): False, (22, 0): True, (3, 0): True, (7, 59): True, (8, 0): False}
        for (ora, minuto), atteso in attesi.items():
            self.assertEqual(bacheca.e_notte(datetime(2026, 12, 25, ora, minuto)), atteso, (ora, minuto))

    def test_il_bot_dice_alla_famiglia_che_di_notte_il_messaggio_aspetta(self):
        self.assertIn("mattino", famiglia.di_alla_nonna("Buonanotte", "Marco", NOTTE))
        self.assertNotIn("mattino", famiglia.di_alla_nonna("Ciao", "Marco", GIORNO))


class VolumeDiNotte(Base):
    def suona(self, pezzi, adesso):
        """Suona con un finto aplay e restituisce i campioni che gli sono arrivati."""
        ricevuto = bytearray()
        with mock.patch("voce.subprocess.Popen") as aplay, mock.patch("voce.VOLUME_NOTTE", 0.5):
            aplay.return_value.stdin.write.side_effect = ricevuto.extend
            voce.suona(pezzi, 22050, adesso)
        return list(array.array("h", bytes(ricevuto)))

    def test_di_notte_il_volume_si_abbassa(self):
        audio = array.array("h", [1000, -2000]).tobytes()
        self.assertEqual(self.suona([audio], NOTTE), [500, -1000])

    def test_di_giorno_il_volume_resta_pieno(self):
        audio = array.array("h", [1000, -2000]).tobytes()
        self.assertEqual(self.suona([audio], GIORNO), [1000, -2000])

    def test_di_notte_un_pezzo_spezzato_a_meta_campione_non_rovina_il_suono(self):
        audio = array.array("h", [1000, -2000, 3000]).tobytes()
        self.assertEqual(self.suona([audio[:3], audio[3:]], NOTTE), [500, -1000, 1500])


class FrasiSenzaRisposta(Base):
    def test_se_claude_non_risponde_le_sue_parole_arrivano_alla_famiglia(self):
        with self.assertRaises(ConnectionError):
            main.capisci_e_rispondi(b"\0\0", lambda pcm: "Sono caduta", senza_rete)
        sospesi.manda(senza_rete)
        self.assertIn("Sono caduta", self.inviati[0])

    def test_se_la_trascrizione_non_va_la_frase_si_recupera_quando_torna(self):
        self.telegram = False
        with self.assertRaises(ConnectionError):
            main.capisci_e_rispondi(b"\1\0", senza_rete, None)
        sospesi.manda(senza_rete)
        self.telegram = True
        sospesi.manda(lambda pcm: "Sono caduta" if pcm == b"\1\0" else "")
        self.assertIn("Sono caduta", self.inviati[0])

    def test_non_rimanda_quello_che_e_gia_partito(self):
        sospesi.aggiungi_detto("Sono caduta")
        sospesi.manda(senza_rete)
        sospesi.manda(senza_rete)
        self.assertEqual(len(self.inviati), 1)

    def test_se_telegram_non_va_riprova(self):
        sospesi.aggiungi_detto("Sono caduta")
        self.telegram = False
        sospesi.manda(senza_rete)
        self.telegram = True
        sospesi.manda(senza_rete)
        self.assertEqual(len(self.inviati), 1)

    def test_se_solo_la_trascrizione_non_va_avvisa_una_volta_sola(self):
        sospesi.aggiungi_audio(b"\1\0")
        sospesi.manda(senza_rete)
        sospesi.manda(senza_rete)
        self.assertEqual(len(self.inviati), 1)
        self.assertIn("non riesce a capire", self.inviati[0])

    def test_un_rumore_non_diventa_un_messaggio(self):
        sospesi.aggiungi_audio(b"\1\0")
        sospesi.manda(lambda pcm: "")
        sospesi.manda(senza_rete)
        self.assertEqual(self.inviati, [])

    def test_tante_frasi_restano_sotto_il_limite_di_telegram(self):
        for i in range(60):
            sospesi.aggiungi_detto(f"{i} " + "parola " * 30)
        sospesi.manda(senza_rete)
        self.assertTrue(all(len(t) <= 4096 for t in self.inviati))
        self.assertEqual(sum(t.count("«") for t in self.inviati), 60)

    def test_audio_piu_vecchio_di_un_giorno_si_cancella(self):
        sospesi.aggiungi_audio(b"\1\0", datetime.now() - timedelta(hours=25))
        sospesi.manda(senza_rete)
        self.assertEqual(self.inviati, [])
        self.assertEqual(list(sospesi.CARTELLA_SOSPESI.iterdir()), [])

    def test_un_avviso_non_partito_si_rimanda(self):
        self.telegram = False
        self.assertIn("NON partito", strumenti.avvisa_famiglia("Vuole uscire"))
        self.telegram = True
        sospesi.manda(senza_rete)
        self.assertIn("Vuole uscire", self.inviati[0])

    def test_una_frase_a_cui_nina_ha_risposto_non_va_in_sospeso(self):
        self.assertEqual(main.capisci_e_rispondi(b"\0\0", lambda pcm: "Ciao", lambda d: "Eccomi"), "Eccomi")
        sospesi.manda(senza_rete)
        self.assertEqual(self.inviati, [])


if __name__ == "__main__":
    unittest.main()
