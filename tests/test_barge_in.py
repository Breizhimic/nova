"""
Barge-in par empreinte (core/listener.py : surveille_ta_voix, reprise de phrase).

Sans micro ni modèle : l'audio est un signal-code. Niveau 0,2 = écho de Nova,
niveau 0,6 = ta voix. Le VAD factice entend « parole » dans les deux (c'est le
piège réel : l'écho EST de la parole pour un VAD) ; le vérificateur factice ne
reconnaît que ta voix, et seulement si elle domine la fenêtre — comme Timbre.

Scénarios réels verrouillés :
  - Nova ne se coupe pas sur son propre écho ;
  - quand tu parles par-dessus elle, la coupure arrive vite : la fenêtre GLISSE
    sur ta voix au lieu d'accumuler depuis le début de l'écho (l'ancienne façon
    rejetait l'écho, repartait de zéro, et ta phrase courte était finie avant) ;
  - le début de ta phrase, consommé par la surveillance, n'est pas perdu :
    record_utterance le reprend, et la file n'est pas purgée entre les deux.
"""

import queue
import threading
import time
import unittest

import _bootstrap  # noqa: F401

import numpy as np

from core.listener import Listener, FRAME, SAMPLE_RATE

ECHO, TOI = 0.2, 0.6


class _VADFactice:
    def reset(self):
        pass

    def probability(self, fenetre):
        return 1.0 if float(np.abs(fenetre).max()) > 0.1 else 0.0


class _FocusIdentite:
    def push(self, x):
        class _P:
            audio = np.asarray(x, dtype=np.float32)
        return _P()


class _VerifFactice:
    """« C'est toi » si au moins 60 % de la fenêtre est à ton niveau."""

    def __init__(self):
        self.appels = 0

    def nouveau_focus(self):
        return _FocusIdentite()

    def verify(self, fenetre, source="focus"):
        self.appels += 1
        if len(fenetre) < int(1.5 * SAMPLE_RATE):
            return False
        return float(np.mean(np.abs(fenetre) > 0.4)) >= 0.6


class _File(queue.Queue):
    def __init__(self, blocs):
        super().__init__()
        self.servis = 0
        for b in blocs:
            self.put(b)

    def get(self, block=True, timeout=None):
        v = super().get(block, timeout)
        self.servis += 1
        return v


class _Fin:
    def __init__(self, q):
        self.q = q

    def is_set(self):
        return self.q.empty()


def _signal(*morceaux):
    """_signal((ECHO, 3.0), (TOI, 2.0)) : niveaux constants par segment."""
    return np.concatenate([np.full(int(s * SAMPLE_RATE), niv, dtype=np.float32)
                           for niv, s in morceaux])


def _listener(audio, bloc=533):
    # 533 et pas 512 : les blocs réels font rarement 512 après rééchantillonnage.
    l = Listener.__new__(Listener)
    l._q = _File([audio[i:i + bloc] for i in range(0, len(audio), bloc)])
    l._read_lock = threading.Lock()
    l._yield_request = threading.Event()
    l._muted = threading.Event()
    l._vad_barge = _VADFactice()
    l._drain_queue = lambda: None        # la file est le signal rejoué
    return l, bloc


class TestSurveillance(unittest.TestCase):
    def test_ne_se_coupe_pas_sur_son_echo(self):
        l, _ = _listener(_signal((ECHO, 8.0)))
        v = _VerifFactice()
        self.assertFalse(l.surveille_ta_voix(_Fin(l._q), v))
        self.assertGreater(v.appels, 10, "la vérification doit tourner pendant l'écho")

    def test_te_reconnait_vite_par_dessus_l_echo(self):
        """Écho 3 s puis toi : coupure en moins de 1,5 s après ton début."""
        l, bloc = _listener(_signal((ECHO, 3.0), (TOI, 3.0)))
        self.assertTrue(l.surveille_ta_voix(_Fin(l._q), _VerifFactice()))
        t = l._q.servis * bloc / SAMPLE_RATE
        self.assertGreater(t, 3.0, "coupée AVANT que tu parles")
        self.assertLess(t - 3.0, 1.5, "la fenêtre doit glisser sur ta voix")

    def test_garde_le_debut_de_ta_phrase(self):
        l, _ = _listener(_signal((ECHO, 3.0), (TOI, 3.0)))
        self.assertTrue(l.surveille_ta_voix(_Fin(l._q), _VerifFactice(), garde_s=2.5))
        suite = l._prend_suite()
        self.assertIsNotNone(suite)
        self.assertEqual(len(suite), int(2.5 * SAMPLE_RATE))
        self.assertGreater(float(np.mean(suite > 0.4)), 0.3, "ta voix doit être dans l'audio gardé")
        self.assertIsNone(l._prend_suite(), "l'audio gardé ne sert qu'une fois")

    def test_bilan_dans_le_log(self):
        """Premier essai réel : le barge-in ne s'est jamais déclenché et n'a laissé
        AUCUNE trace. Chaque surveillance doit maintenant écrire son bilan."""
        class _VerifScore(_VerifFactice):
            def verify_score(self, fenetre, source="focus"):
                return self.verify(fenetre, source), 0.12

        l, _ = _listener(_signal((ECHO, 4.0)))
        with self.assertLogs("core.listener", level="INFO") as journal:
            l.surveille_ta_voix(_Fin(l._q), _VerifScore())
        bilan = [m for m in journal.output if "surveillance" in m and "verifications" in m]
        self.assertEqual(len(bilan), 1, journal.output)
        self.assertIn("meilleur score 0.12", bilan[0])
        self.assertIn("pas de coupure", bilan[0])

    def test_rend_la_main_a_l_ecoute_active(self):
        """Invariant d'interblocage : une écoute active passe avant la surveillance."""
        l, _ = _listener(_signal((ECHO, 8.0)))
        l._yield_request.set()
        self.assertFalse(l.surveille_ta_voix(_Fin(l._q), _VerifFactice()))
        self.assertFalse(l._read_lock.locked(), "le verrou doit être rendu")


class TestReprise(unittest.TestCase):
    def test_set_muted_ne_purge_pas_la_suite(self):
        l = Listener.__new__(Listener)
        l._q = queue.Queue()
        l._muted = threading.Event()
        l._q.put(np.ones(FRAME, np.float32))
        l._garde_pour_suite(np.zeros(FRAME, np.float32))
        l.set_muted(False)
        self.assertFalse(l._q.empty(), "la suite de ta phrase a été jetée")

    def test_set_muted_purge_sans_barge_in(self):
        """Comportement d'origine conservé : sans barge-in, la reprise purge."""
        l = Listener.__new__(Listener)
        l._q = queue.Queue()
        l._muted = threading.Event()
        l._q.put(np.ones(FRAME, np.float32))
        l.set_muted(False)
        self.assertTrue(l._q.empty())

    def test_suite_perimee(self):
        l = Listener.__new__(Listener)
        l._suite = (time.monotonic() - 120, np.ones(FRAME, np.float32))
        self.assertIsNone(l._prend_suite())

    def test_record_utterance_reprend_le_debut_puis_la_file(self):
        """L'ordre compte : le début gardé PUIS la suite dans la file, sans purge."""
        recus = []

        class _Detecteur:
            is_speaking = False

            def reset(self):
                pass

            def feed(self, chunk):
                recus.append(float(chunk[0]))
                if len(recus) == 1:
                    return "start"
                return "end" if chunk[0] == 9.0 else None

            def get_utterance(self):
                return np.ones(10, dtype=np.int16)

        l = Listener.__new__(Listener)
        l._q = queue.Queue()
        l._detector = _Detecteur()
        l._garde_pour_suite(np.full(FRAME * 2, 1.0, np.float32))     # début gardé
        l._q.put(np.full(FRAME, 2.0, np.float32))                     # suite dans la file
        l._q.put(np.full(FRAME, 9.0, np.float32))                     # fin de phrase
        self.assertIsNotNone(l._record_utterance_locked(30, None))
        self.assertEqual(recus, [1.0, 1.0, 2.0, 9.0])


if __name__ == "__main__":
    unittest.main()
