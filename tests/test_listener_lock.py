"""
Test du verrou micro (core/listener.py).

Contexte : une confirmation vocale s'exécute dans le thread du cerveau pendant
que la boucle principale peut, elle aussi, vouloir lire le micro. Deux
consommateurs sur la même Queue se volent les chunks. On sérialise donc avec
_read_lock — mais un verrou naïf provoque un INTERBLOCAGE quand la surveillance
barge-in le détient jusqu'à la fin d'une réponse qui attend justement cette
confirmation. D'où _yield_request : l'écoute active est prioritaire.

Ces tests vérifient les deux propriétés, sans micro ni modèle.
"""

import sys
import threading
import types
import unittest

import _bootstrap  # noqa: F401


def _install_stubs():
    """Remplace sounddevice et core.vad : aucun matériel audio ici."""
    if "sounddevice" not in sys.modules:
        sd = types.ModuleType("sounddevice")
        sd.InputStream = object
        sd.query_devices = lambda *a, **k: {"name": "stub", "max_input_channels": 1,
                                            "default_samplerate": 16000, "hostapi": 0}
        sd.query_hostapis = lambda *a, **k: [{"name": "STUB"}]
        sd.default = types.SimpleNamespace(device=(0, 0))
        sd.WasapiSettings = object
        sys.modules["sounddevice"] = sd
    if "core.vad" not in sys.modules:
        vad = types.ModuleType("core.vad")
        vad.SileroVAD = lambda *a, **k: None
        vad.UtteranceDetector = object
        sys.modules["core.vad"] = vad


_install_stubs()

try:
    import numpy as np
    from core.listener import Listener
    DISPO = True
except Exception:                      # numpy absent : on saute proprement
    DISPO = False


class _DetecteurMuet:
    """Détecteur qui ne déclenche jamais : la boucle tourne sans rien produire."""
    threshold = 0.5
    is_speaking = False
    current_duration_ms = 0.0
    _frames = []

    def reset(self):
        pass

    def feed(self, chunk):
        return None

    def get_utterance(self):
        return np.empty(0, dtype="int16")


def _listener_nu(chunks=0):
    """Listener sans micro : uniquement l'état nécessaire aux deux lectures."""
    import queue
    l = Listener.__new__(Listener)
    l._q = queue.Queue()
    for _ in range(chunks):
        l._q.put(np.zeros(512, dtype="float32"))
    l._muted = threading.Event()
    l._read_lock = threading.Lock()
    l._yield_request = threading.Event()
    l._detector = _DetecteurMuet()
    l._barge_detector = _DetecteurMuet()
    return l


def _alimente(listener, stop):
    """Simule le flux micro : la Queue se remplit en continu, comme en vrai.

    Sans ça les lectures passent leur temps dans le timeout d'1 s de
    `Queue.get` et le test mesurerait l'attente au lieu du verrou (les deux
    lecteurs vident la file au démarrage)."""
    def boucle():
        while not stop.is_set():
            listener._q.put(np.zeros(512, dtype="float32"))
            stop.wait(0.002)
    t = threading.Thread(target=boucle, daemon=True)
    t.start()
    return t


@unittest.skipUnless(DISPO, "numpy/listener indisponible")
class TestPrioriteEcouteActive(unittest.TestCase):
    def test_pas_d_interblocage_avec_le_barge_in(self):
        """record_utterance doit récupérer le micro même si une surveillance
        barge-in tourne — sinon une confirmation vocale gèle Nova."""
        l = _listener_nu()
        stop_flux = threading.Event()
        _alimente(l, stop_flux)
        self.addCleanup(stop_flux.set)
        jamais = threading.Event()          # le moniteur n'est jamais arrêté
        moniteur_fini = threading.Event()

        def moniteur():
            l.wait_for_speech(jamais, threshold=0.85, min_speech_ms=400)
            moniteur_fini.set()

        t = threading.Thread(target=moniteur, daemon=True)
        t.start()
        threading.Event().wait(0.2)         # laisse le moniteur prendre le verrou

        fini = threading.Event()

        def ecoute():
            l.record_utterance(max_seconds=0.3)
            fini.set()

        threading.Thread(target=ecoute, daemon=True).start()

        self.assertTrue(fini.wait(5), "interblocage : record_utterance n'a jamais rendu la main")
        self.assertTrue(moniteur_fini.wait(2), "le moniteur barge-in n'a pas rendu le verrou")

    def test_verrou_libere_apres_lecture(self):
        """Après une écoute, le verrou et le drapeau de priorité sont propres."""
        l = _listener_nu()
        stop_flux = threading.Event()
        _alimente(l, stop_flux)
        self.addCleanup(stop_flux.set)
        l.record_utterance(max_seconds=0.1)
        self.assertFalse(l._yield_request.is_set())
        self.assertTrue(l._read_lock.acquire(timeout=0.5))
        l._read_lock.release()

    def test_deux_ecoutes_serialisees(self):
        """Deux record_utterance concurrents ne se marchent pas dessus."""
        l = _listener_nu()
        stop_flux = threading.Event()
        _alimente(l, stop_flux)
        self.addCleanup(stop_flux.set)
        simultanes, maximum = [0], [0]
        verrou_compteur = threading.Lock()
        vrai_locked = l._record_utterance_locked

        def instrumente(max_seconds, on_partial):
            with verrou_compteur:
                simultanes[0] += 1
                maximum[0] = max(maximum[0], simultanes[0])
            try:
                return vrai_locked(max_seconds, on_partial)
            finally:
                with verrou_compteur:
                    simultanes[0] -= 1

        l._record_utterance_locked = instrumente
        threads = [threading.Thread(target=lambda: l.record_utterance(max_seconds=0.15))
                   for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)
        self.assertEqual(maximum[0], 1, "plusieurs lecteurs du micro en parallele")


if __name__ == "__main__":
    unittest.main()
