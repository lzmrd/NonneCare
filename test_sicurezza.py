"""Test senza rete: messaggi della famiglia di notte, frasi senza risposta, avvisi ripetuti, registro condiviso.

    python -m unittest test_sicurezza
"""
import array
import asyncio
import multiprocessing
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config

config.DATI = Path(tempfile.mkdtemp(prefix="test_nina_"))  # prima di importare gli altri moduli

import bacheca  # noqa: E402
import famiglia  # noqa: E402
import main  # noqa: E402
import nina  # noqa: E402
import registro  # noqa: E402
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
        self.nina._turno = lambda *_: "Sono qui."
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


class AvvisiRipetuti(Base):
    """Un avviso che nessuno ha visto si ripete, finché un familiare scrive al bot."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict("os.environ", {"FAMIGLIA_CHAT_ID": "1,2"})
        p.start()
        self.addCleanup(p.stop)
        self.inizio = datetime.now()

    def dopo(self, **quanto):
        sospesi.ripeti_avviso(self.inizio + timedelta(seconds=2, **quanto))

    def scrive(self, handler=None, chat=1, quando=None):
        """Un messaggio Telegram che arriva al bot."""
        async def niente(*_, **__):
            return "Va bene."
        messaggio = SimpleNamespace(text="Arrivo", date=(quando or datetime.now()).astimezone(), reply_text=niente)
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=chat, send_action=niente), message=messaggio,
                                 effective_message=messaggio, effective_user=SimpleNamespace(first_name="Marco"))
        with mock.patch("famiglia.chiedi_all_agente", niente):
            asyncio.run((handler or famiglia.messaggio)(update, None))

    def test_se_nessuno_risponde_si_ripete_ogni_cinque_minuti(self):
        strumenti.avvisa_famiglia("È caduta")
        self.dopo(minutes=4)
        self.assertEqual(len(self.inviati), 1)
        self.dopo(minutes=5)
        self.dopo(minutes=6)
        self.assertEqual(len(self.inviati), 2)
        self.assertIn("È caduta", self.inviati[1])
        self.dopo(minutes=11)
        self.assertEqual(len(self.inviati), 3)

    def test_dopo_un_ora_smette(self):
        strumenti.avvisa_famiglia("È caduta")
        for minuti in range(1, 180):
            self.dopo(minutes=minuti)
        self.assertLessEqual(len(self.inviati), 13)
        self.assertGreaterEqual(len(self.inviati), 11)

    def test_il_primo_avviso_dice_come_fermare_le_ripetizioni(self):
        strumenti.avvisa_famiglia("È caduta")
        self.assertIn("scrivete qui", self.inviati[0])

    def test_se_un_familiare_scrive_smette_e_gli_altri_lo_sanno(self):
        strumenti.avvisa_famiglia("È caduta")
        self.scrive()
        self.assertIn("Marco", self.inviati[1])
        self.dopo(minutes=30)
        self.assertEqual(len(self.inviati), 2)

    def test_chi_scrive_dopo_la_chiusura_non_manda_altri_messaggi_a_tutti(self):
        strumenti.avvisa_famiglia("È caduta")
        self.scrive()
        self.scrive()
        self.assertEqual(len(self.inviati), 2)

    def test_un_messaggio_scritto_prima_dell_avviso_non_lo_ferma(self):
        strumenti.avvisa_famiglia("È caduta")
        self.scrive(quando=self.inizio - timedelta(minutes=1))
        self.dopo(minutes=5)
        self.assertEqual(len(self.inviati), 2)
        self.assertIn("RIPETO", self.inviati[1])

    def test_un_estraneo_non_lo_ferma(self):
        strumenti.avvisa_famiglia("È caduta")
        self.scrive(chat=99)
        self.dopo(minutes=5)
        self.assertIn("RIPETO", self.inviati[1])

    def test_la_radio_accesa_lo_ripete_da_sola(self):
        strumenti.avvisa_famiglia("È caduta")
        sei_minuti_fa = (datetime.now() - timedelta(minutes=6)).timestamp()
        os.utime(sospesi.AVVISO_APERTO, (sei_minuti_fa, sei_minuti_fa))
        with mock.patch("sospesi.threading.Thread") as filo, mock.patch("sospesi.time.sleep", side_effect=SystemExit):
            sospesi.avvia(senza_rete)
            with self.assertRaises(SystemExit):  # un solo giro del filo, poi si ferma
                filo.call_args.kwargs["target"]()
        self.assertIn("RIPETO", self.inviati[1])

    def test_anche_un_vocale_lo_ferma(self):
        import telegram
        app = []
        with mock.patch("famiglia.TELEGRAM_TOKEN", "1:a"), \
                mock.patch("telegram.ext.Application.run_polling", lambda s, *a, **k: app.append(s)):
            famiglia.main()
        chat = telegram.Chat(1, "private")
        vocale = telegram.Update(1, message=telegram.Message(
            1, datetime.now().astimezone(), chat, voice=telegram.Voice("a", "a", 3)))
        trovati = [h.callback for h in app[0].handlers[0] if h.check_update(vocale)]
        self.assertEqual(len(trovati), 1)
        strumenti.avvisa_famiglia("È caduta")
        self.scrive(trovati[0])
        self.dopo(minutes=30)
        self.assertEqual(len(self.inviati), 2)

    def test_se_arriva_un_secondo_avviso_si_ripetono_tutti_e_due(self):
        strumenti.avvisa_famiglia("È caduta")
        strumenti.avvisa_famiglia("Le fa male una gamba")
        self.dopo(minutes=5)
        self.assertEqual(len(self.inviati), 3)
        self.assertIn("È caduta", self.inviati[2])
        self.assertIn("Le fa male una gamba", self.inviati[2])

    def test_se_telegram_non_va_la_ripetizione_parte_appena_torna(self):
        strumenti.avvisa_famiglia("È caduta")
        self.telegram = False
        self.dopo(minutes=5)
        self.telegram = True
        self.dopo(minutes=6)
        self.assertEqual(len(self.inviati), 2)

    def test_un_avviso_partito_in_ritardo_si_ripete(self):
        self.telegram = False
        strumenti.avvisa_famiglia("È caduta")
        self.dopo(hours=2)  # intanto è passata l'ora
        self.telegram = True
        sospesi.manda(senza_rete)
        self.assertEqual(len(self.inviati), 1)
        self.dopo(minutes=5)
        self.assertEqual(len(self.inviati), 2)
        self.assertIn("È caduta", self.inviati[1])

    def test_una_frase_senza_risposta_non_si_ripete(self):
        sospesi.aggiungi_detto("Che ore sono?")
        sospesi.manda(senza_rete)
        self.dopo(minutes=5)
        self.assertEqual(len(self.inviati), 1)

    def test_se_un_familiare_scrive_mentre_la_ripetizione_parte_l_avviso_resta_chiuso(self):
        strumenti.avvisa_famiglia("È caduta")

        def invia(testo):
            sospesi.avviso_visto(datetime.now() + timedelta(seconds=1))
            return self._invia(testo)
        with mock.patch("avvisi.invia", invia):
            self.dopo(minutes=5)
        self.dopo(minutes=11)
        self.assertEqual(len(self.inviati), 2)


class QuandoClaudeNonDaUnaRisposta(Base):
    """Se Claude rifiuta, o non scrive niente, Nina dice la frase di riserva e i figli leggono le parole di lei."""

    def nina_con(self, motivo, blocchi=()):
        uso = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0)
        with mock.patch("anthropic.Anthropic") as claude:
            claude.return_value.messages.create.return_value = SimpleNamespace(
                stop_reason=motivo, content=list(blocchi), usage=uso)
            return nina.Nina()

    def test_se_claude_rifiuta_le_sue_parole_arrivano_ai_figli(self):
        self.assertIn("sono qui con te", self.nina_con("refusal").rispondi("Voglio farla finita"))
        sospesi.manda(senza_rete)
        self.assertIn("Voglio farla finita", self.inviati[0])

    def test_se_claude_non_scrive_niente_le_sue_parole_arrivano_ai_figli(self):
        self.nina_con("max_tokens").rispondi("Sono caduta")
        sospesi.manda(senza_rete)
        self.assertIn("Sono caduta", self.inviati[0])

    def test_se_il_promemoria_della_pillola_non_riesce_non_arriva_niente(self):
        self.nina_con("refusal").parla_per_prima("È l'ora della pillola")
        sospesi.manda(senza_rete)
        self.assertEqual(self.inviati, [])

    def test_una_risposta_normale_non_arriva_ai_figli(self):
        testo = SimpleNamespace(type="text", text="Raccontami.")
        self.assertEqual(self.nina_con("end_turn", [testo]).rispondi("Ciao"), "Raccontami.")
        sospesi.manda(senza_rete)
        self.assertEqual(self.inviati, [])


def _scrivi_tante_righe(chi):
    for i in range(150):
        registro.annota(chi, numero=i)


class RegistroCondiviso(Base):
    """La radio e il bot sono due programmi che scrivono nello stesso registro."""

    def test_radio_e_bot_insieme_non_rompono_la_catena(self):
        registro.annota("avvio")
        processi = multiprocessing.get_context("fork")
        scrittori = [processi.Process(target=_scrivi_tante_righe, args=(chi,)) for chi in ("radio", "bot")]
        for s in scrittori:
            s.start()
        for s in scrittori:
            s.join()
        registro.annota("fine")
        integro, spiegazione = registro.verifica()
        self.assertTrue(integro, spiegazione)
        self.assertEqual(len(registro.FILE.read_text(encoding="utf-8").splitlines()), 302)

    def test_una_riga_lasciata_a_meta_dalla_corrente_staccata_non_ferma_la_radio(self):
        registro.annota("nonna", testo="Ciao")
        with registro.FILE.open("a", encoding="utf-8") as f:
            f.write('{"ora": "2026-12-25T03:12:00", "tipo": "non')
        registro.annota("nonna", testo="Sono sveglia")
        integro, spiegazione = registro.verifica()
        self.assertTrue(integro, spiegazione)
        self.assertEqual(len(registro.FILE.read_text(encoding="utf-8").splitlines()), 2)

    def test_una_riga_cambiata_si_scopre_ancora(self):
        for testo in ("uno", "due", "tre"):
            registro.annota("nonna", testo=testo)
        registro.FILE.write_text(registro.FILE.read_text(encoding="utf-8").replace("due", "DUE"), encoding="utf-8")
        self.assertFalse(registro.verifica()[0])

    def test_righe_lunghe_e_accenti_non_rompono_la_catena(self):
        for _ in range(3):
            registro.annota("resoconto", testo="è " * 9000)
        self.assertTrue(registro.verifica()[0])


if __name__ == "__main__":
    unittest.main()
