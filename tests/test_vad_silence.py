"""
Fin de phrase (core/vad.py : UtteranceDetector, config vad.silence_ms).

Baisser silence_ms fait gagner du temps à chaque tour, mais au-dessous de la
pause naturelle de l'utilisateur ENTRE deux phrases, Nova coupe la demande en
deux et répond à la moitié. Mesure sur ses enregistrements (Silero réel) : la
pause entre les deux phrases de ma_voix.wav dure 544 ms (17 fenêtres de 32 ms).
500 ms la coupait ; 600 ms la garde. Ces tests verrouillent ce plancher.
"""

import os
import unittest

import _bootstrap  # noqa: F401

import numpy as np
import yaml

from core.vad import UtteranceDetector, WINDOW_MS, WINDOW_SAMPLES

PAUSE_MESUREE_MS = 544
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _VADParFenetre:
    """VAD factice : rejoue une suite de probabilités, une par fenêtre."""

    def __init__(self, probas):
        self.probas = list(probas)

    def reset(self):
        pass

    def probability(self, fenetre):
        return self.probas.pop(0) if self.probas else 0.0


def _evenements(silence_ms, pause_ms):
    """Phrase 1 (0,6 s), pause, phrase 2 (0,6 s), puis silence : combien de « end » ?"""
    parole = [0.9] * 19
    pause = [0.1] * round(pause_ms / WINDOW_MS)
    probas = parole + pause + parole + [0.0] * 60
    det = UtteranceDetector(_VADParFenetre(probas), silence_ms=silence_ms)
    fins = 0
    for _ in range(len(probas)):
        if det.feed(np.zeros(WINDOW_SAMPLES, dtype=np.int16)) == "end":
            fins += 1
            det.get_utterance()
    return fins


class TestPauseEntreDeuxPhrases(unittest.TestCase):
    def test_la_config_garde_la_phrase_entiere(self):
        cfg = yaml.safe_load(open(os.path.join(RACINE, "config.yaml"), encoding="utf-8"))
        silence = cfg["vad"]["silence_ms"]
        self.assertEqual(_evenements(silence, PAUSE_MESUREE_MS), 1,
                         f"silence_ms={silence} coupe ta pause de {PAUSE_MESUREE_MS} ms entre "
                         "deux phrases : Nova repondrait a la moitie de ta demande")

    def test_500_coupait_la_demande(self):
        """Le réglage d'abord proposé : la mesure l'a écarté."""
        self.assertEqual(_evenements(500, PAUSE_MESUREE_MS), 2)


if __name__ == "__main__":
    unittest.main()
