"""
Biais de vocabulaire de Whisper en veille (core/transcriber.py).

Scenario reel : en veille, Whisper `small` tournait SANS initial_prompt « pour
aller vite ». Sur les enregistrements de l'utilisateur, « Nova » dit depuis le
fond de la piece n'etait alors reconnu que 2 fois sur 6 — Whisper entendait
« au revoir », « nouveau ». Avec le prompt : 6 sur 6, et aucun faux
declenchement supplementaire. Ces tests verrouillent que le prompt part bien
dans les DEUX modes, sans charger le moindre modele.
"""

import unittest

import _bootstrap  # noqa: F401

from core.transcriber import Transcriber


class _FauxModele:
    """Enregistre les arguments recus au lieu de transcrire."""

    def __init__(self):
        self.appels = []

    def transcribe(self, audio, **kw):
        self.appels.append(kw)
        return [], None


def _transcriber(prompt="Nova, ESILV, Breizhimic."):
    t = Transcriber.__new__(Transcriber)      # __init__ chargerait large-v3 sur le GPU
    t.language = "fr"
    t.initial_prompt = prompt
    t._denoise = False
    t.model = _FauxModele()
    t.wake_model = _FauxModele()
    return t


class TestPromptEnVeille(unittest.TestCase):
    def test_veille_garde_le_biais_de_vocabulaire(self):
        """Le cas qui ratait « Nova » de loin : fast=True doit envoyer le prompt."""
        t = _transcriber()
        t.transcribe([0.0] * 160, fast=True)
        appel = t.wake_model.appels[-1]
        self.assertEqual(appel["initial_prompt"], "Nova, ESILV, Breizhimic.")
        self.assertEqual(appel["beam_size"], 1, "la veille doit rester rapide")

    def test_conversation_inchangee(self):
        t = _transcriber()
        t.transcribe([0.0] * 160)
        appel = t.model.appels[-1]
        self.assertEqual(appel["initial_prompt"], "Nova, ESILV, Breizhimic.")
        self.assertEqual(appel["beam_size"], 5)

    def test_sans_prompt_configure(self):
        """stt.initial_prompt vide : on n'invente pas de prompt."""
        t = _transcriber(prompt=None)
        t.transcribe([0.0] * 160, fast=True)
        self.assertIsNone(t.wake_model.appels[-1]["initial_prompt"])


if __name__ == "__main__":
    unittest.main()
