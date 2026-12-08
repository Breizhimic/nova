"""
Plantage d'espeak-ng pendant la synthèse (core/speaker.py : _synthetise).

Scénario réel (nova.log, 17:50:16) : Nova lit une longue réponse sur les rêves.
Vers la fin, « access violation writing 0x00007FF83BA004E0 » dans espeak-ng (le
moteur de phonèmes de Kokoro, appelé via ctypes), puis les DEUX phrases
suivantes échouent de la même façon, à la même seconde : la fin de la réponse
n'est jamais dite. phonemizer garde UNE instance espeak en cache, et une
violation d'accès laisse ses variables globales corrompues.

Ces tests verrouillent :
  - l'instance corrompue est remplacée, et la phrase retentée : rien n'est perdu ;
  - seule une erreur native (OSError) déclenche ce remplacement ;
  - deux threads ne synthétisent jamais en même temps (espeak n'est pas fait
    pour : ses globales sont partagées par tout le processus).
"""

import threading
import time
import unittest
from unittest import mock

import _bootstrap  # noqa: F401

import numpy as np

import core.speaker as speaker_mod
from core.speaker import KokoroSpeaker

VIOLATION = "exception: access violation writing 0x00007FF83BA004E0"


class _KokoroCorrompu:
    """Comme espeak après une violation d'accès : TOUT échoue ensuite, tant que
    l'instance n'a pas été remplacée."""

    def __init__(self, plantages=1):
        self.plantages = plantages
        self.corrompu = False
        self.dites = []

    def create(self, texte, **k):
        if self.plantages:
            self.plantages -= 1
            self.corrompu = True
        if self.corrompu:
            raise OSError(VIOLATION)
        self.dites.append(texte)
        return np.zeros(10, np.float32), 24000

    def reinitialise(self):
        self.corrompu = False
        return True


def _speaker(kokoro):
    s = KokoroSpeaker.__new__(KokoroSpeaker)       # pas de modèle chargé
    s._kokoro = kokoro
    s._voice, s._speed, s._lang = "af_heart", 1.0, "en-us"
    s._pron_fixes, s._effect_preset = {}, "none"
    s._play_samples = lambda samples, sr, cb: None   # pas de son
    return s


class TestRepriseApresPlantage(unittest.TestCase):
    def test_la_fin_de_la_reponse_est_dite(self):
        """Le scénario réel, rejoué dans le lecteur de flux."""
        k = _KokoroCorrompu()
        s = _speaker(k)
        with mock.patch.object(speaker_mod, "_reinitialise_espeak", side_effect=k.reinitialise):
            s.speak_stream_start()
            s.speak_stream_feed("Purpose theories are many. Dreams may help with emotions. "
                                "That's the gist of it!")
            s.speak_stream_end()
        self.assertEqual(len(k.dites), 3, f"phrases perdues ; dites : {k.dites}")

    def test_say_profite_aussi_de_la_reprise(self):
        k = _KokoroCorrompu()
        s = _speaker(k)
        with mock.patch.object(speaker_mod, "_reinitialise_espeak", side_effect=k.reinitialise):
            s.say("That action is sensitive. Do you confirm?")
        self.assertTrue(k.dites, "la confirmation n'a pas été dite")

    def test_un_seul_nouvel_essai(self):
        """Si l'instance neuve plante aussi, on n'insiste pas en boucle."""
        k = _KokoroCorrompu()
        s = _speaker(k)
        with mock.patch.object(speaker_mod, "_reinitialise_espeak", return_value=True) as reinit:
            with self.assertRaises(OSError):
                s._synthetise("Hello.")
        self.assertEqual(reinit.call_count, 1)

    def test_erreur_ordinaire_sans_reinitialisation(self):
        """Un texte trop long (ValueError de Kokoro) n'a rien à voir avec espeak."""
        class _Kokoro:
            def create(self, texte, **k):
                raise ValueError("text is too long")

        s = _speaker(_Kokoro())
        with mock.patch.object(speaker_mod, "_reinitialise_espeak") as reinit:
            with self.assertRaises(ValueError):
                s._synthetise("Hello.")
        reinit.assert_not_called()


class TestUnAppelALaFois(unittest.TestCase):
    def test_deux_threads_ne_synthetisent_pas_ensemble(self):
        """Une confirmation vocale (say) pendant que le lecteur de flux parle."""
        etat = {"en_cours": 0, "max": 0}
        verrou = threading.Lock()

        class _KokoroLent:
            def create(self, texte, **k):
                with verrou:
                    etat["en_cours"] += 1
                    etat["max"] = max(etat["max"], etat["en_cours"])
                time.sleep(0.05)
                with verrou:
                    etat["en_cours"] -= 1
                return np.zeros(10, np.float32), 24000

        s = _speaker(_KokoroLent())
        fils = [threading.Thread(target=s._synthetise, args=(f"Phrase {i}.",)) for i in range(4)]
        for f in fils:
            f.start()
        for f in fils:
            f.join()
        self.assertEqual(etat["max"], 1, "deux synthèses espeak en même temps")


class TestReinitialisationReelle(unittest.TestCase):
    def test_une_instance_neuve_phonemise(self):
        """Avec le vrai phonemizer : le cache est vidé, et l'instance neuve marche."""
        try:
            import importlib
            from kokoro_onnx.tokenizer import Tokenizer
            cache = importlib.import_module("phonemizer.phonemize")._PHONEMIZER_CACHE
        except Exception as e:
            self.skipTest(f"kokoro_onnx / phonemizer absents ({type(e).__name__})")
        t = Tokenizer()
        self.assertTrue(t.phonemize("Hello there.", "en-us"))
        anciennes = list(cache.values())        # gardées en vie : pas de réemploi d'id
        self.assertTrue(speaker_mod._reinitialise_espeak())
        self.assertEqual(len(cache), 0)
        self.assertTrue(t.phonemize("Hello there.", "en-us"), "l'instance neuve ne marche pas")
        self.assertTrue(cache, "aucune instance neuve en cache")
        for neuve in cache.values():
            self.assertFalse(any(neuve is a for a in anciennes), "c'est l'ancienne instance")


if __name__ == "__main__":
    unittest.main()
