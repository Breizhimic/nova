"""
Pont entre l'agent Python et l'interface (fenetre pywebview).

On n'utilise PAS de websocket (instable dans pywebview sur localhost).
A la place : le pont natif pywebview.
  - Python -> JS : window.evaluate_js("...")  pour pousser des evenements
  - JS -> Python : via l'API exposee (classe Api)

Evenements pousses vers l'interface :
  - ui.add_message(role, text)       : ajoute une bulle (role = "user"|"nova")
  - ui.set_state(text)               : change le texte d'etat
  - ui.set_speaking(on)              : active/desactive l'animation de parole
  - ui.set_audio_level(level)        : niveau audio 0..1 en temps reel (anime les lignes)
"""

import json
import threading


import logging

log = logging.getLogger(__name__)


class UIBridge:
    def __init__(self):
        self._window = None
        self._ready = threading.Event()

    def attach(self, window):
        """Lie la fenetre pywebview une fois creee."""
        self._window = window
        self._ready.set()

    def _js(self, code):
        """Execute du JS dans l'interface, sans planter si la fenetre n'est pas prete."""
        if self._window is None:
            return
        try:
            self._window.evaluate_js(code)
        except Exception as e:
            # On log au lieu de masquer, pour diagnostiquer les soucis de thread
            log.info(f"[UI] evaluate_js a echoue : {type(e).__name__}: {e}")

    # --- Evenements pousses vers l'interface ---

    def add_message(self, role, text):
        safe = json.dumps(text)  # echappe guillemets, retours ligne, etc.
        self._js(f"window.uiAddMessage({json.dumps(role)}, {safe});")

    def stream_message(self, role, text):
        """Ajoute une bulle qui se remplit progressivement (animation locale)."""
        self._js(f"window.uiStreamMessage({json.dumps(role)}, {json.dumps(text)});")

    # --- Streaming REEL des tokens (le texte arrive du modele au fur et a mesure) ---
    def stream_start(self, role="nova"):
        self._js(f"window.uiStreamStart({json.dumps(role)});")

    def stream_delta(self, text):
        self._js(f"window.uiStreamDelta({json.dumps(text)});")

    def stream_end(self, final_text=""):
        self._js(f"window.uiStreamEnd({json.dumps(final_text)});")

    def set_tool(self, text):
        """Affiche l'indicateur d'outil en cours ('' pour le cacher)."""
        self._js(f"window.uiSetTool({json.dumps(text or '')});")

    def set_partial(self, text):
        """Transcription PARTIELLE en direct (bulle utilisateur provisoire)."""
        self._js(f"window.uiSetPartial({json.dumps(text or '')});")

    def set_muted(self, on):
        """Reflete l'etat du bouton mute dans l'interface."""
        self._js(f"window.uiSetMuted({str(bool(on)).lower()});")

    def set_state(self, text):
        self._js(f"window.uiSetState({json.dumps(text)});")

    def set_speaking(self, on):
        self._js(f"window.uiSetSpeaking({str(bool(on)).lower()});")

    def set_audio_level(self, level):
        # level : float 0..1
        self._js(f"window.uiSetAudioLevel({float(level):.3f});")

    # ------------------------------------------------------------------
    # PANNEAUX : Nova change d'interface selon la demande.
    #
    # La voix reste l'interface principale ; le panneau est l'ECRAN qui
    # l'accompagne. Un « genre » = un gabarit cote HTML ("mail_briefing"...).
    # Ajouter une vue = ajouter un gabarit, sans toucher a ce fichier.
    # ------------------------------------------------------------------
    def show_panel(self, genre: str, data: dict):
        """Affiche un panneau. `data` est serialise en JSON pour le gabarit."""
        try:
            charge = json.dumps(data, ensure_ascii=False, default=str)
        except Exception as e:
            log.info(f"[UI] Panneau '{genre}' non serialisable : {e}")
            return
        self._js(f"window.uiShowPanel({json.dumps(genre)}, {json.dumps(charge)});")

    def hide_panel(self):
        self._js("window.uiHidePanel();")

    def panel_selection(self):
        """Identifiants coches dans le panneau ; [] si tout est decoche ; None si
        aucune selection n'est connue (pas de fenetre, aucun panneau affiche).

        Permet a la VOIX de valider une selection ajustee a la SOURIS :
        tu decoches deux lignes, tu dis « vas-y », et Nova agit sur ce qui
        reste coche.
        """
        if self._window is None:
            return None
        try:
            brut = self._window.evaluate_js("window.uiPanelSelection && window.uiPanelSelection()")
            if isinstance(brut, str):
                brut = json.loads(brut)
            return None if brut is None else [str(x) for x in brut]
        except Exception as e:
            log.info(f"[UI] Lecture de la selection impossible : {e}")
            return None


# Instance globale partagee par l'agent
bridge = UIBridge()