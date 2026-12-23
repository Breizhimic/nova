"""
Confirmation vocale des actions sensibles (Jarvis.voice_confirm).

Les accords etaient cherches AVANT les refus, et en sous-chaine : « Non, pas
d'accord » contient « d'accord », « Google » contient « go ». Nova repondait
« All right. » et fermait l'application, eteignait le PC ou envoyait le mail.
"""

import threading
import unittest

import _bootstrap  # noqa: F401
from test_agent_barge import _importe_agent


class TestReponseALaConfirmation(unittest.TestCase):
    def _confirme(self, *reponses):
        """Joue voice_confirm avec ces transcriptions ; rend (accord, phrases dites)."""
        try:
            agent = _importe_agent()
        except Exception as e:
            self.skipTest(f"agent.py inimportable ({type(e).__name__}: {e})")
        suite, dites = iter(reponses), []
        j = agent.Jarvis.__new__(agent.Jarvis)
        j._confirm_active = threading.Event()
        j._say = lambda texte, *a, **k: dites.append(texte)
        j.listener = type("_Micro", (), {
            "record_utterance": lambda self, **k: [0.0] * 16000})()
        j.transcriber = type("_Stt", (), {"transcribe": lambda self, audio: next(suite)})()
        return j.voice_confirm("Close chrome"), dites

    def test_un_refus_n_est_jamais_un_accord(self):
        for phrase in ("Non.", "Non, pas d'accord.", "Non, je ne confirme pas.",
                       "Je ne suis pas d’accord.", "Non, laisse Google tranquille.",
                       "Annule, je n'ai pas dit oui.", "Ouais non, laisse tomber.",
                       "No, don't confirm.", "Attends !"):
            with self.subTest(phrase):
                self.assertFalse(self._confirme(phrase)[0])

    def test_un_accord_reste_un_accord(self):
        for phrase in ("Oui.", "Ouais, vas-y.", "D’accord.", "OK.", "Je confirme.", "Yes."):
            with self.subTest(phrase):
                self.assertTrue(self._confirme(phrase)[0])

    def test_reponse_incomprise_deux_fois_annule(self):
        self.assertFalse(self._confirme("Google.", "Il fait beau.")[0])

    def test_la_question_dit_quelle_action(self):
        self.assertIn("Close chrome", self._confirme("Non.")[1][0])


if __name__ == "__main__":
    unittest.main()
