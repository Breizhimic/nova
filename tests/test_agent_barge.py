"""
Orchestration du barge-in dans agent.py (_respond_streaming_pipeline).

Scénario réel, premier essai en conditions réelles : Nova ne se coupait JAMAIS.
Le journal l'a montré : « surveillance 1.7 s : parole 0 % » au moment exact où
Groq avait fini de GÉNÉRER sa réponse (1,4 s), alors que Nova a mis ensuite
~50 s à la LIRE. La surveillance était arrêtée avant speak_stream_end(), qui
attend la fin de la lecture : toute la parole de Nova passait sans moniteur.
Les bancs ne pouvaient pas le voir — ils surveillaient l'audio en entier.

Ce test rejoue l'orchestration réelle avec un LLM instantané et une voix lente.
"""

import sys
import threading
import time
import unittest

import _bootstrap  # noqa: F401

def _importe_agent():
    """agent.py importé au moment du TEST, jamais au chargement du module.

    Importé au chargement (premier fichier par ordre alphabétique), il tirait
    core.brain avec le VRAI registre d'outils avant que test_brain_chaining
    n'installe sa doublure : les tests de chaînage ont alors exécuté de vrais
    outils sur le PC de l'utilisateur (4 Bloc-notes, Chrome, « bonjour » tapé).
    """
    # Importer agent.py écrirait aussi dans le VRAI nova.log de l'utilisateur.
    import core.logging_setup as _ls
    _ls.setup_logging = lambda *a, **k: None
    import agent
    return agent


class _Listener:
    def __init__(self):
        self.en_surveillance = threading.Event()

    def set_muted(self, muted):
        pass

    def flush(self):
        pass

    def surveille_ta_voix(self, stop_event, verificateur):
        self.en_surveillance.set()
        while not stop_event.is_set():
            time.sleep(0.01)
        self.en_surveillance.clear()
        return False


class _Speaker:
    """Voix lente : la lecture dure bien après la fin de la génération."""

    def __init__(self, listener):
        self.listener = listener
        self.surveille_pendant_la_lecture = None

    def speak_stream_start(self):
        pass

    def speak_stream_feed(self, texte):
        pass

    def speak_stream_end(self):
        time.sleep(0.4)                          # Nova lit encore...
        self.surveille_pendant_la_lecture = self.listener.en_surveillance.is_set()

    def interrupt(self):
        pass


class _Brain:
    def chat(self, texte, on_delta=None):
        if on_delta:
            on_delta("Here is a long answer. ")
        return "Here is a long answer."         # générée instantanément (Groq)


class TestSurveillanceCouvreLaLecture(unittest.TestCase):
    def _jarvis(self):
        try:
            agent = _importe_agent()
        except Exception as e:      # dépendances lourdes absentes : on saute proprement
            self.skipTest(f"agent.py inimportable ({type(e).__name__}: {e})")
        j = agent.Jarvis.__new__(agent.Jarvis)
        j.listener = _Listener()
        j.speaker = _Speaker(j.listener)
        j.brain = _Brain()
        j.name = "Nova"
        j._barge_in = True
        j._barge_verif = object()
        j._barge_threshold, j._barge_min_ms = 0.85, 400
        j._thinking = threading.Event()
        j._confirm_active = threading.Event()
        j._cancel_current = False
        j._manual_mute = False
        j._post_speech_delay = 0.0
        j._is_speaking = False
        return j

    def test_la_surveillance_dure_jusqu_a_la_fin_de_la_lecture(self):
        j = self._jarvis()
        j._respond_streaming_pipeline("raconte-moi comment marchent les rêves")
        self.assertTrue(j.speaker.surveille_pendant_la_lecture,
                        "la surveillance s'est arrêtée avant la fin de la lecture : "
                        "personne n'écoute pendant que Nova parle")
        time.sleep(0.05)
        self.assertFalse(j.listener.en_surveillance.is_set(),
                         "la surveillance doit s'arrêter une fois la lecture finie")


class TestFermeturePendantQueNovaParle(unittest.TestCase):
    """nova.log, 25/10 : Nova fermee a 21:48:07, elle synthetise encore a 21:48:29,
    et espeak plante (« access violation writing 0x...04E0 ») parce que Python a
    deja libere sa DLL. Les trois plantages du journal terminent tous leur session."""

    def test_plus_aucune_synthese_apres_la_fermeture(self):
        try:
            agent = _importe_agent()
        except Exception as e:
            self.skipTest(f"agent.py inimportable ({type(e).__name__}: {e})")
        import numpy as np
        from core.speaker import KokoroSpeaker

        dites, premiere = [], threading.Event()

        class _Kokoro:
            def create(self, texte, **k):
                dites.append(texte)
                return np.zeros(10, np.float32), 24000

        s = KokoroSpeaker.__new__(KokoroSpeaker)
        s._kokoro, s._voice, s._speed, s._lang = _Kokoro(), "af_heart", 1.0, "en-us"
        s._pron_fixes, s._effect_preset = {}, "none"
        s._sd = type("_Sd", (), {"stop": staticmethod(lambda: None)})
        s._play_samples = lambda *a: (premiere.set(), time.sleep(0.3))   # lecture lente

        j = agent.Jarvis.__new__(agent.Jarvis)
        j._stop, j._awake, j.speaker = threading.Event(), threading.Event(), s
        j.icon = type("_Icone", (), {"stop": lambda self: None})()

        s.speak_stream_start()
        s.speak_stream_feed("First sentence is here. Second sentence is here. Third one too. ")
        self.assertTrue(premiere.wait(5))
        j._fermeture_propre()                       # l'utilisateur ferme la fenetre
        s._player_thread.join(5)
        self.assertEqual(len(dites), 1, f"Nova parle encore apres sa fermeture : {dites}")
        self.assertTrue(j._cancel_current, "la reponse en cours doit etre abandonnee")


if __name__ == "__main__":
    unittest.main()
