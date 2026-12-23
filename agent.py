"""
=====================================================================
 NOVA - agent vocal (orchestration)
=====================================================================
Reveil  : "Hey Nova" (wake word) OU wake_hotkey (Ctrl+Alt+N par defaut)
Veille  : "au revoir" OU wake_hotkey
Fenetre : hotkey (Alt+J) -> affiche / masque, Nova continue de tourner
Couper  : cancel_hotkey (Ctrl+Alt+Espace) -> coupe la parole en cours

Architecture threads : UN SEUL thread maitre (_main_loop) qui alterne
entre deux phases selon l'etat _awake :
  - veille  -> ecoute passive du wake word
  - eveille -> conversation
Cela evite toute collision de threads sur le micro.

Autres threads : raccourcis clavier, icone systray, boucle de
proactivite (rappels d'agenda). La fenetre pywebview DOIT rester
dans le thread principal.

Lancer :  python agent.py       (ou lancer_nova.vbs, sans console)
=====================================================================
"""

import os
import re
import sys
import threading

import logging
from core.logging_setup import setup_logging
# Console + fichier rotatif (nova.log a la racine) : utile quand Nova tourne en
# arriere-plan via pythonw, sans console.
setup_logging(logfile=os.path.join(os.path.dirname(os.path.abspath(__file__)), "nova.log"))
log = logging.getLogger("nova.agent")

# Injection des DLL NVIDIA (cuBLAS/cuDNN) AVANT l'import de faster-whisper/torch.
# Logique centralisee dans core/nvidia_dll.py.
# (Le backend F5-TTS a ete archive : c'est lui qui imposait de s'importer avant
#  torch ; sans lui, cette contrainte d'ordre disparait.)
from core.nvidia_dll import add_nvidia_dll_dirs
add_nvidia_dll_dirs()

import keyboard
import pystray
from PIL import Image, ImageDraw

# Windows : definit un identifiant d'application distinct pour que la fenetre
# ait sa propre icone dans la barre des taches (au lieu de celle de python.exe).
try:
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("nova.assistant.vocal.1")
except Exception:
    pass

from core.config import load_config
from core.listener import Listener
from core.transcriber import Transcriber
from core.speaker import make_speaker
from core.brain import Brain
from core.wake import WakeDetector
from core.ui_bridge import bridge as ui

# Reponses a une confirmation, en MOTS ENTIERS : cherche en sous-chaine, « go »
# etait trouve dans « Google ». Au moindre mot de refus on annule, meme pour
# « oui, pas de souci » : redemander coute une phrase, se tromper une action.
_RE_REFUS = re.compile(r"\b(non|nan|pas|jamais|annule[rz]?|arrête|attends|laisse|stop|"
                       r"no|nope|not|don't|never|cancel)\b")
_RE_ACCORD = re.compile(r"\b(oui|ouais|confirme|vas[- ]y|d'accord|ok|okay|go|"
                        r"yes|yeah|confirm|sure)\b")

GOODBYE_WORDS = ["au revoir", "à plus", "a plus", "bonne nuit", "bye", "dors"]


class Jarvis:
    def __init__(self):
        self.cfg = load_config()
        self.name = self.cfg.get("agent_name", "Jarvis")
        self.hotkey = self.cfg.get("hotkey", "alt+j")

        wake = self.cfg.get("wake", {})
        # wake.enabled: false -> plus d'ecoute passive du wake word. Le reveil se
        # fait alors uniquement au raccourci wake_hotkey (sinon Nova ne pourrait
        # plus jamais se reveiller : c'etait le cas avant, ce reglage etait lu
        # puis jamais utilise).
        self.wake_enabled = wake.get("enabled", True)
        self.wake_hotkey = self.cfg.get("wake_hotkey", "ctrl+alt+n")
        # Raccourci d'annulation (coupe la parole de Nova). Volontairement
        # distinct de Echap par defaut : un hook global sur Echap se declenchait
        # dans TOUTES tes applications.
        self.cancel_hotkey = self.cfg.get("cancel_hotkey", "ctrl+alt+espace").replace("espace", "space")
        self.wake_detector = WakeDetector(
            name=self.name,
            triggers=wake.get("triggers"),
            extra_variants=wake.get("variants"),
        )

        log.info("[INIT] Chargement des composants...")
        self._configure_files()
        self.speaker = self._make_speaker_safe(self.cfg["tts"])
        self.listener    = Listener(self.cfg["vad"], self.cfg.get("mic"))
        self.transcriber = Transcriber(self.cfg["stt"])
        self.brain       = Brain(self.cfg["llm"], confirm_callback=self.voice_confirm,
                                 agent_name=self.name, tool_callback=self._on_tool_ui)

        # Branche le niveau audio de la voix sur l'interface (anime les lignes)
        self.speaker.set_level_callback(ui.set_audio_level)

        self._awake = threading.Event()   # set = mode conversation
        self._stop  = threading.Event()   # set = arret total
        self._just_woke = threading.Event()  # set = vient d'etre reveille (pour dire "je t'ecoute")
        self.icon = None
        self._window = None
        self._window_visible = True
        # Demarrer en arriere-plan (fenetre cachee) : pratique au demarrage du PC
        self._start_hidden = bool(self.cfg.get("start_hidden", False))
        self._wake_response = self.cfg.get("wake_response", "À votre écoute, Monsieur.")
        # Delai apres la parole avant de relancer l'ecoute (evite l'auto-detection)
        self._post_speech_delay = float(self.cfg.get("post_speech_delay", 1.0))
        self._is_speaking = False
        self._cancel_current = False
        self._manual_mute = False   # bouton mute de l'interface (micro coupe a la demande)
        self._thinking = threading.Event()      # set = un tour LLM est en cours
        self._confirm_active = threading.Event()  # set = confirmation vocale en cours
        # Barge-in : tu coupes Nova en lui parlant pendant qu'elle parle.
        # Sur haut-parleurs, le micro entend aussi SA voix : seule une empreinte
        # vocale (Alkove Focus + Timbre, cf. core/voiceprint.py) distingue la
        # tienne. Sans empreinte, le barge-in se DESACTIVE : l'ancien repli sur le
        # VAD seul coupait Nova sur son propre écho, à chaque phrase (mesuré :
        # 2 auto-coupures sur 2 passes silencieuses en test réel).
        bi = self.cfg.get("barge_in", {}) or {}
        self._barge_in = bool(bi.get("enabled", False))
        self._barge_threshold = float(bi.get("threshold", 0.85))
        self._barge_min_ms = int(bi.get("min_speech_ms", 400))
        try:
            from core.voiceprint import prepare_barge_in
            self._barge_in, self._barge_verif, msg = prepare_barge_in(bi)
        except Exception as e:          # alkove absent : import impossible
            self._barge_in, self._barge_verif = False, None
            msg = f"DÉSACTIVÉ : {e}"
        log.info(f"[BARGE] {msg}")
        # Diagnostic (opt-in) : garde l'audio de chaque surveillance pour la rejouer
        # hors ligne. Ce sont des enregistrements de TA voix : dossier ignoré par git.
        if self._barge_in and bi.get("debug_audio", False):
            self.listener._barge_debug_dir = os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "essais_alkove", "barge")
            log.info(f"[BARGE] debug_audio actif : {self.listener._barge_debug_dir}")
        log.info("[INIT] Pret.")

    # ------------------------------------------------------------------
    def _make_speaker_safe(self, tts_cfg):
        """Charge le backend TTS. En cas d'echec, affiche l'erreur COMPLETE
        et arrete l'agent (pas de bascule silencieuse : on veut reparer)."""
        backend = (tts_cfg.get("backend") or "pyttsx3").lower()
        try:
            return make_speaker(tts_cfg)
        except Exception as e:
            import traceback
            log.info("=" * 60)
            log.info(f"[TTS] ECHEC du chargement du backend '{backend}' :")
            log.info(f"      {type(e).__name__}: {e}")
            log.info("-" * 60)
            traceback.print_exc()
            log.info("=" * 60)
            log.info("[TTS] L'agent s'arrete. Corrige l'erreur ci-dessus puis relance.")
            raise

    def _configure_files(self):
        """Configure les permissions d'acces aux fichiers depuis la config."""
        import os
        from core.tools import files_tool

        files_cfg = self.cfg.get("files", {})

        def expand(paths):
            out = []
            for p in (paths or []):
                full = os.path.expanduser(p)
                if os.path.isdir(full):
                    out.append(full)
            return out

        rw = expand(files_cfg.get("read_write"))
        ro = expand(files_cfg.get("read_only"))
        # Lecture = rw + ro ; Ecriture = rw seulement
        files_tool.configure(read_dirs=rw + ro, write_dirs=rw)

    # ------------------------------------------------------------------
    def _demarre_moniteur_barge(self, sur_coupure=None):
        """Ouvre le micro et lance la surveillance barge-in pendant que Nova parle.
        Renvoie l'Event qui l'arrete.

        UN SEUL moniteur pour les deux chemins de parole (_say et
        _respond_streaming_pipeline). Ils en avaient chacun une copie : un
        correctif applique a l'un n'aurait pas suivi dans l'autre — le meme piege
        que les deux nettoyeurs de texte, deja paye une fois (cf. text_utils.py).

        sur_coupure : appele juste AVANT speaker.interrupt() (le pipeline s'en
        sert pour cesser d'alimenter la voix).
        """
        self.listener.set_muted(False)
        self.listener.flush()
        stop_monitor = threading.Event()

        def _monitor():
            # Une exception dans un thread démon n'arrive PAS dans nova.log : elle
            # part sur la console, que Nova n'a pas en pythonw. Le barge-in mourait
            # donc sans laisser de trace. On la journalise.
            try:
                if self._barge_verif is not None:
                    # Ta voix seulement : Focus écrase l'écho, Timbre vérifie (fenêtre
                    # glissante). Le début de ta phrase est gardé pour la suite.
                    coupe = self.listener.surveille_ta_voix(stop_monitor, self._barge_verif)
                else:
                    # Mode casque : le micro n'entend pas Nova, le VAD seul suffit.
                    coupe = self.listener.wait_for_speech(stop_monitor,
                                                          threshold=self._barge_threshold,
                                                          min_speech_ms=self._barge_min_ms)
            except Exception:
                log.exception("[BARGE] La surveillance a plante")
                return
            if coupe:
                log.info("[*] Barge-in : parole detectee -> coupure de Nova.")
                if sur_coupure is not None:
                    sur_coupure()
                self.speaker.interrupt()

        threading.Thread(target=_monitor, daemon=True).start()
        return stop_monitor

    def _say(self, text: str, state_after: str | None = None):
        """Fait parler Nova en coupant le micro (anti auto-detection).

        Sequence : mute -> parle -> delai post-parole -> demute (qui purge la
        Queue). Le mute empeche le callback micro d'empiler la voix de Nova ou
        sa lecture de fichier ; le delai laisse WASAPI liberer le device avant
        de reprendre l'ecoute. _is_speaking reste sous try/finally pour ne
        jamais rester bloque a True (sinon le micro serait mort en permanence).
        """
        import time as _t, threading

        # --- Mode BARGE-IN : on garde le micro ouvert pendant que Nova parle et
        # on surveille une prise de parole de l'utilisateur pour la couper. ---
        if self._barge_in:
            self._is_speaking = True
            stop_monitor = self._demarre_moniteur_barge()
            try:
                self.speaker.say(text)
            finally:
                stop_monitor.set()
                self._is_speaking = False
                # purge la Queue, repart propre — sans lever un mute manuel
                self.listener.set_muted(self._manual_mute)
            if state_after is not None:
                ui.set_state(state_after)
            return

        # --- Mode normal : micro coupe pendant la parole (anti auto-detection). ---
        self.listener.set_muted(True)
        self._is_speaking = True
        try:
            self.speaker.say(text)
        finally:
            self._is_speaking = False
            _t.sleep(self._post_speech_delay)
            # purge la Queue puis reactive l'ecoute (sauf mute manuel)
            self.listener.set_muted(self._manual_mute)
        if state_after is not None:
            ui.set_state(state_after)

    # ------------------------------------------------------------------
    def voice_confirm(self, action_description: str) -> bool:
        """Demande une confirmation vocale (appelee depuis le thread du cerveau).

        _confirm_active previent la boucle principale qu'une confirmation est en
        cours : elle prolonge alors son attente au lieu de considerer le tour LLM
        comme expire et de se remettre a lire le micro en parallele (deux
        consommateurs sur la meme Queue audio).
        """
        log.info(f"[CONFIRM] Action sensible : {action_description}")
        self._confirm_active.set()
        try:
            # L'action est DITE : confirmer sans savoir quoi, ni a qui, ne
            # protege de rien (un mail partait vers un destinataire jamais cite).
            self._say(f"{action_description}. Do you confirm? Say yes or no.")
            for tentative in range(2):
                audio = self.listener.record_utterance(max_seconds=8)
                if audio is None or len(audio) < 1600:
                    if tentative == 0:
                        self._say("I didn't hear you. Yes or no?")
                        continue
                    self._say("Still nothing. Cancelling, to be safe.")
                    return False
                answer = self.transcriber.transcribe(audio).lower().replace("’", "'")
                log.info(f"[CONFIRM] Reponse : '{answer}'")
                # Le REFUS d'abord : « Non, pas d'accord » contient « d'accord »
                # et executait l'action.
                if _RE_REFUS.search(answer):
                    self._say("All right, cancelling.")
                    return False
                if _RE_ACCORD.search(answer):
                    self._say("All right.")
                    return True
                if tentative == 0:
                    self._say("I didn't catch that. Say yes or no.")
            self._say("I didn't understand. Cancelling, to be safe.")
            return False
        finally:
            self._confirm_active.clear()

    # ------------------------------------------------------------------
    def _await_llm(self, future, timeout=120):
        """Attend la reponse du cerveau, en prolongeant tant qu'une confirmation
        vocale est en cours (sinon le timeout ferait repartir la boucle micro
        pendant que la confirmation ecoute encore)."""
        import concurrent.futures
        import time as _t
        deadline = _t.time() + timeout
        prolongations = 0
        while True:
            try:
                return future.result(timeout=max(1.0, deadline - _t.time()))
            except concurrent.futures.TimeoutError:
                # Prolongations BORNEES : une confirmation qui ne se termine
                # jamais ne doit pas bloquer la boucle audio indefiniment.
                if self._confirm_active.is_set() and prolongations < 3:
                    prolongations += 1
                    log.info("[LLM] Confirmation vocale en cours : attente prolongee (%d/3).",
                             prolongations)
                    deadline = _t.time() + 60
                    continue
                return "Sorry, that took too long to think through."
            except Exception as e:
                log.info(f"[LLM] Erreur pendant la reponse : {e}")
                return "Sorry, something went wrong."

    # ------------------------------------------------------------------
    # Indicateur d'outil en cours (affiche dans le HUD)
    _TOOL_LABELS = {
        "open_app": "ouverture d'une application…", "close_app": "fermeture d'une application…",
        "open_url": "ouverture du navigateur…", "web_search": "recherche web…",
        "answer_from_web": "recherche d'une réponse…", "play_youtube": "recherche YouTube…",
        "search_files": "recherche de fichiers…", "open_file": "ouverture du fichier…",
        "read_file": "lecture d'un fichier…", "summarize_document": "lecture du document…",
        "analyze_screen": "analyse de l'écran…", "read_screen_text": "lecture de l'écran…",
        "get_weather": "météo…", "create_note": "création d'une note…",
        "add_to_note": "mise à jour d'une note…", "set_timer": "réglage d'un minuteur…",
        "set_alarm": "réglage d'une alarme…", "type_text": "saisie du texte…",
        "manage_window": "gestion de la fenêtre…", "system_status": "état du système…",
        "media_control": "contrôle média…", "set_volume": "réglage du volume…",
    }

    def _on_tool_ui(self, name):
        """Appele par le cerveau avant d'executer un outil : affiche l'indicateur."""
        try:
            ui.set_tool(self._TOOL_LABELS.get(name, "action en cours…"))
        except Exception:
            pass

    def get_settings(self):
        """Valeurs courantes pour le panneau de reglages de l'interface."""
        sp, br = self.speaker, self.brain
        return {
            "tts_speed": float(getattr(sp, "_speed", 1.0) or 1.0),
            "voice": getattr(sp, "_voice", "") or "",
            "llm_mode": getattr(br, "_mode", "fallback"),
            "mic_name": (self.cfg.get("mic", {}) or {}).get("name", "") or "",
        }

    def save_settings(self, payload):
        """Applique (a chaud si possible) et persiste les reglages de l'interface."""
        try:
            payload = payload or {}
            sp, br = self.speaker, self.brain
            updates = {}
            # Vitesse TTS (appliquee immediatement)
            if payload.get("tts_speed") not in (None, ""):
                spd = max(0.5, min(float(payload["tts_speed"]), 2.0))
                try: sp._speed = spd
                except Exception: pass
                updates.setdefault("tts", {})["kokoro_speed"] = spd
            # Voix TTS (appliquee des la prochaine phrase)
            if payload.get("voice"):
                v = str(payload["voice"]).strip()
                try: sp._voice = v
                except Exception: pass
                updates.setdefault("tts", {})["voice"] = v
            # Mode LLM (applique immediatement)
            if payload.get("llm_mode") in ("groq", "ollama", "fallback"):
                mode = payload["llm_mode"]
                try:
                    br._mode = mode
                    br._use_groq = mode in ("groq", "fallback")
                    br._use_ollama = mode in ("ollama", "fallback")
                except Exception: pass
                updates.setdefault("llm", {})["mode"] = mode
            # Micro (necessite un redemarrage pour rouvrir le flux)
            if "mic_name" in payload:
                updates.setdefault("mic", {})["name"] = str(payload.get("mic_name") or "")
            from core.config import save_overrides
            ok = save_overrides(updates)
            log.info("[SETTINGS] Enregistre : %s", updates)
            return {"ok": bool(ok), "restart": "mic" in updates}
        except Exception as e:
            log.info(f"[SETTINGS] Erreur : {e}")
            return {"ok": False, "error": str(e)}

    def panel_action(self, action, ids):
        """Execute une action declenchee depuis un BOUTON de panneau.

        Le meme outil reste appelable a la voix : les deux chemins aboutissent
        au meme code, il n'y a pas de logique en double. La confirmation vocale
        n'est pas redemandee ici : le clic vaut accord.
        """
        from core.tools.registry import execute_tool
        log.info("[PANEL] %s sur %d element(s)", action, len(ids or []))
        try:
            resultat = str(execute_tool(action, {}, self.brain._vision_cfg))
        except Exception as e:
            log.info(f"[PANEL] Echec de {action} : {e}")
            return {"ok": False, "message": f"L'action a échoué : {e}"}
        try:
            ui.add_message("nova", resultat)
            self._say(resultat, state_after="À L'ÉCOUTE")
        except Exception:
            pass
        return {"ok": True, "message": resultat}

    def toggle_mute(self):
        """Coupe/reactive le micro instantanement (bouton mute de l'interface),
        sans passer par la veille : Nova reste eveillee mais n'ecoute plus."""
        self._manual_mute = not self._manual_mute
        try:
            self.listener.set_muted(self._manual_mute)
        except Exception:
            pass
        ui.set_muted(self._manual_mute)
        if self._manual_mute:
            ui.set_state("MICRO COUPÉ")
        else:
            ui.set_state("À L'ÉCOUTE" if self._awake.is_set() else "EN VEILLE")
        log.info("[*] Mute %s.", "ON" if self._manual_mute else "OFF")

    # ------------------------------------------------------------------
    # PROACTIVITE : Nova previent d'elle-meme (rappels d'agenda a venir).
    # On alerte par NOTIFICATION + message UI (pas par la voix, pour ne pas
    # entrer en conflit avec la boucle audio en cours).
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_event_dt(date, heure):
        import datetime as _dt
        import re as _re
        m = _re.search(r"(\d{1,2})[:hH](\d{2})?", heure or "")
        try:
            y, mo, d = [int(x) for x in str(date).split("-")[:3]]
            return _dt.datetime(y, mo, d, int(m.group(1)), int(m.group(2) or 0))
        except Exception:
            return None

    def _proactive_alert(self, text):
        log.info(f"[PROACTIF] {text}")
        try:
            ui.add_message("nova", text)
        except Exception:
            pass
        try:
            from core.tools import _builtin_impl as impl
            impl._notify_windows("Nova", text)
        except Exception:
            pass

    def _proactivity_loop(self):
        import time as _t
        import datetime as _dt
        announced = set()
        while not self._stop.is_set():
            try:
                if self.cfg.get("proactivity", True):
                    from core.tools.plugins import _store
                    now = _dt.datetime.now()
                    for e in _store.load("nova_agenda.json", []):
                        heure = (e.get("heure") or "").strip()
                        if not heure:
                            continue
                        key = f"{e.get('date', '')} {heure} {e.get('titre', '')}"
                        if key in announced:
                            continue
                        dt = self._parse_event_dt(e.get("date", ""), heure)
                        if dt is None:
                            continue
                        delta = (dt - now).total_seconds()
                        if 0 <= delta <= 900:   # dans les 15 prochaines minutes
                            announced.add(key)
                            mins = max(1, int(delta // 60))
                            self._proactive_alert(
                                f"Rappel : « {e.get('titre', '')} » dans {mins} minute(s).")
            except Exception as ex:
                log.info(f"[PROACTIF] boucle : {ex}")
            _t.sleep(30)

    # ------------------------------------------------------------------
    # THREAD MAITRE UNIQUE : alterne veille <-> conversation
    # ------------------------------------------------------------------
    def _main_loop(self):
        import traceback
        while not self._stop.is_set():
            try:
                # Mute manuel : micro coupe instantanement (sans passer en veille).
                if self._manual_mute and not self._is_speaking:
                    import time as _t
                    _t.sleep(0.1)
                    continue
                if self._awake.is_set():
                    self._handle_conversation_turn()
                else:
                    self._handle_wake_turn()
            except Exception as e:
                log.info(f"[ERREUR boucle audio] {e}")
                traceback.print_exc()
                import time as _t
                _t.sleep(0.5)  # evite une boucle d'erreur trop rapide

    def _handle_wake_turn(self):
        """Un cycle d'ecoute passive : cherche le wake word."""
        # wake.enabled: false -> aucune ecoute passive, reveil au raccourci seul.
        # On ne consomme ni micro ni GPU tant que Nova dort.
        if not self.wake_enabled:
            import time as _t
            _t.sleep(0.2)
            return
        # Ne pas ecouter pendant que Nova parle (evite l'auto-detection)
        if self._is_speaking:
            import time as _t
            _t.sleep(0.1)
            return
        audio = self.listener.record_utterance(max_seconds=15)
        if self._stop.is_set() or self._awake.is_set():
            return
        if self._is_speaking:  # re-verifie apres l'enregistrement
            return
        if audio is None or len(audio) < 1600:
            return
        text = self.transcriber.transcribe(audio, fast=True).lower()   # veille = modele rapide
        if not text:
            return
        log.info(f"[VEILLE] entendu: {text}")
        if self.wake_detector.detect(text):
            log.info("[*] Wake word detecte !")
            self._awake.set()
            self._just_woke.set()
            self._update_icon()
            self._show_window()          # ouvre l'interface automatiquement
            ui.set_state("À L'ÉCOUTE")

    def _handle_conversation_turn(self):
        """Un cycle de conversation active."""
        # Annonce une phrase de reveil une seule fois
        if self._just_woke.is_set():
            self._just_woke.clear()
            ui.set_state(f"{self.name.upper()} PARLE")
            try:
                self._say(self._wake_response, state_after="À L'ÉCOUTE")
            except Exception as e:
                log.info(f"[ERREUR] wake_response : {e}")
                ui.set_state("À L'ÉCOUTE")

        # STT partiel (opt-in) : transcription en direct affichee au fur et a mesure.
        partial_cb = None
        if self.cfg.get("stt", {}).get("partial", False):
            def partial_cb(audio_part):
                try:
                    txt = self.transcriber.transcribe(audio_part, fast=True)
                    if txt:
                        ui.set_partial(txt)
                except Exception:
                    pass

        audio = self.listener.record_utterance(on_partial=partial_cb)
        if self._stop.is_set() or not self._awake.is_set():
            ui.set_partial("")
            return
        if audio is None or len(audio) < 1600:
            ui.set_partial("")
            return
        text = self.transcriber.transcribe(audio)
        ui.set_partial("")            # efface la transcription provisoire
        if not text:
            return
        log.info(f"[TOI]   {text}")
        ui.add_message("user", text)   # affiche ta phrase (version finale)
        low = text.lower()

        if any(w in low for w in GOODBYE_WORDS):
            msg = "Goodbye. Call me whenever you need."
            ui.add_message("nova", msg)
            self._say(msg)
            self._awake.clear()
            self._update_icon()
            ui.set_state("EN VEILLE")
            log.info("[*] Mise en veille.")
            self._hide_window()         # cache l'interface en arriere-plan
            return
        if any(w in low for w in ["efface la mémoire", "oublie tout"]):
            self.brain.clear_history()
            ui.add_message("nova", "Memory cleared.")
            self._say("Memory cleared.")
            return

        # Routeur d'intention LOCAL : intentions triviales (heure, volume, media,
        # etat systeme, taches) traitees sans appel LLM -> reponse instantanee.
        if self.cfg.get("fast_intents", True):
            try:
                from core.intent_router import route as _route_intent
                quick = _route_intent(text)
            except Exception as e:
                log.info(f"[ROUTER] ignore : {e}")
                quick = None
            if quick:
                log.info(f"[ROUTER] intention locale -> {quick}")
                # On enregistre l'echange dans l'historique du cerveau meme si le
                # LLM n'a pas ete appele : sinon « quelle heure ? » puis « et dans
                # trois heures ? » repartait de zero, le cerveau n'ayant jamais vu
                # ni la question ni la reponse.
                try:
                    self.brain.note_exchange(text, quick)
                except Exception as e:
                    log.info(f"[ROUTER] note_exchange ignore : {e}")
                ui.add_message("nova", quick)
                self._say(quick, state_after="À L'ÉCOUTE")
                return

        log.info("[*] Reflexion...")
        ui.set_state("RÉFLEXION...")
        self._cancel_current = False

        # PRE-SYNTHESE PIPELINE : streaming LLM + voix qui demarre des la 1re phrase
        # (pendant que le modele genere la suite). Compatible barge-in depuis que
        # _respond_streaming_pipeline sait surveiller ta parole en parallele.
        if (self.cfg.get("llm", {}).get("stream", False)
                and self.cfg.get("tts", {}).get("pipeline", True)
                and hasattr(self.speaker, "speak_stream_start")):
            self._respond_streaming_pipeline(text)
            return

        # Streaming des tokens (opt-in) : la bulle se remplit pendant que le
        # modele genere. Desactive -> comportement precedent (animation locale).
        stream_on = bool(self.cfg.get("llm", {}).get("stream", False))
        streamed = False

        # Lance le LLM dans un thread pour rester interruptible
        import concurrent.futures
        self._thinking.set()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                if stream_on:
                    ui.stream_start("nova")
                    streamed = True

                    def _on_delta(frag):
                        try:
                            ui.stream_delta(frag)
                        except Exception:
                            pass

                    future = ex.submit(self.brain.chat, text, _on_delta)
                else:
                    future = ex.submit(self.brain.chat, text)
                response = self._await_llm(future)
        finally:
            self._thinking.clear()

        ui.set_tool("")   # cache l'indicateur d'outil eventuel
        display = self._clean_for_display(response) if response else ""

        if self._cancel_current:
            log.info("[*] Reponse annulee par l'utilisateur.")
            if streamed:
                ui.stream_end(display)
            ui.set_state("À L'ÉCOUTE")
            self._cancel_current = False
            return

        log.info(f"[{self.name.upper()}] {response}\n")
        if response and self._awake.is_set():
            if streamed:
                ui.stream_end(display)                  # finalise la bulle (version nettoyee)
            else:
                ui.stream_message("nova", display)      # animation locale
            ui.set_state(f"{self.name.upper()} PARLE")
            self._say(response, state_after="À L'ÉCOUTE")
        elif streamed:
            ui.stream_end(display)                      # ferme la bulle meme sans parole

    def _respond_streaming_pipeline(self, text):
        """Streaming LLM + pre-synthese vocale : la voix demarre des la 1re phrase,
        pendant que le modele genere encore la suite (latence minimale).

        Compatible barge-in : quand il est actif, on laisse le micro OUVERT et un
        thread surveille ta prise de parole pour couper Nova. Le lecteur de flux
        teste deja le drapeau d'interruption entre chaque phrase, donc la coupure
        est immediate — il n'y a plus a choisir entre latence basse et interruption.
        """
        import concurrent.futures
        import time as _t
        ui.stream_start("nova")

        barge = self._barge_in
        stop_monitor = threading.Event()
        interrupted = threading.Event()

        if barge:
            stop_monitor = self._demarre_moniteur_barge(sur_coupure=interrupted.set)
        else:
            self.listener.set_muted(True)   # anti auto-detection pendant la reponse

        self._is_speaking = True
        self.speaker.speak_stream_start()
        fed = {"any": False}

        def _on_delta(frag):
            if interrupted.is_set():
                return          # coupe : on arrete d'alimenter la voix
            try:
                ui.stream_delta(frag)                 # texte a l'ecran
                self.speaker.speak_stream_feed(frag)  # ET a la voix (par phrases)
                if frag.strip():
                    fed["any"] = True
            except Exception:
                pass

        self._thinking.set()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                future = ex.submit(self.brain.chat, text, _on_delta)
                response = self._await_llm(future)
            ui.set_tool("")
            # Reponse issue d'un OUTIL (rien n'a ete streame) : on l'AFFICHE d'abord
            # dans la bulle, PUIS on la parle (sinon le texte apparaitrait apres la voix).
            if not fed["any"] and response and not self._cancel_current and not interrupted.is_set():
                ui.stream_delta(self._clean_for_display(response))
                self.speaker.speak_stream_feed(response)
        finally:
            self._thinking.clear()
            self.speaker.speak_stream_end()   # attend la fin de lecture des phrases
            # La surveillance s'arrête APRÈS la lecture, pas après la génération.
            # Arrêtée avant, elle tombait dès que le LLM avait fini d'écrire : Groq
            # génère une réponse en ~1,5 s, Nova la lit en ~50 s, sans aucun
            # moniteur. Premier essai réel : Nova ne se coupait jamais.
            stop_monitor.set()
            self._is_speaking = False
            if not barge:
                _t.sleep(self._post_speech_delay)
            # On ne leve pas un mute que TU as demande depuis l'interface.
            self.listener.set_muted(self._manual_mute)

        log.info(f"[{self.name.upper()}] {response}\n")
        ui.stream_end(self._clean_for_display(response) if response else "")
        ui.set_state("MICRO COUPÉ" if self._manual_mute else "À L'ÉCOUTE")
        self._cancel_current = False

    def _clean_for_display(self, text):
        """Texte prêt pour la bulle de chat (LaTeX lisible, markdown conservé).

        Implémentation partagée avec le nettoyage vocal : core/text_utils.py.
        """
        from core.text_utils import clean_for_display
        return clean_for_display(text)

    def toggle_awake(self):
        """Réveille / rendort Nova au raccourci (sans passer par le wake word).

        Indispensable quand wake.enabled vaut false, pratique sinon.
        """
        if self._awake.is_set():
            self._awake.clear()
            self._just_woke.clear()
            ui.set_state("EN VEILLE")
            log.info("[*] Mise en veille (raccourci).")
        else:
            self._awake.set()
            self._just_woke.set()
            self._show_window()
            ui.set_state("À L'ÉCOUTE")
            log.info("[*] Reveil (raccourci).")
        self._update_icon()

    def _cancel(self):
        """Coupe la parole de Nova et remet l'animation au repos.

        Ne fait RIEN si Nova ne parle pas et ne réfléchit pas : le raccourci est
        un hook clavier GLOBAL, il se déclenche donc aussi quand tu joues, codes
        ou fermes une boîte de dialogue. Avant, chaque appui remettait l'état de
        l'interface à « À L'ÉCOUTE » et levait un mute manuel au passage.
        """
        if not (self._is_speaking or self._thinking.is_set()):
            return
        self._cancel_current = True
        log.info("[*] Annulation demandee (%s).", self.cancel_hotkey)
        # Coupe le streaming TTS (sinon les phrases suivantes continueraient
        # d'etre synthetisees/jouees) PUIS l'audio en cours.
        try:
            self.speaker.interrupt()
        except Exception:
            pass
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        self._is_speaking = False
        # IMPORTANT : on coupe la parole en plein mute -> il faut demuter,
        # sinon le micro resterait sourd jusqu'a la prochaine phrase de Nova.
        # Sauf si TU as coupe le micro toi-meme : on ne leve pas ton mute.
        try:
            self.listener.set_muted(self._manual_mute)
        except Exception:
            pass
        # Remet l'animation de l'interface au repos, dans l'etat REEL de Nova
        ui.set_speaking(False)
        ui.set_audio_level(0.0)
        if self._manual_mute:
            ui.set_state("MICRO COUPÉ")
        else:
            ui.set_state("À L'ÉCOUTE" if self._awake.is_set() else "EN VEILLE")

    # ------------------------------------------------------------------
    def _show_window(self):
        """Affiche la fenetre sans bloquer la boucle audio."""
        if not self._window_visible and self._window is not None:
            self._window_visible = True  # flag immediatement pour eviter les doublons
            def _do():
                try:
                    self._window.show()
                except Exception as e:
                    log.info(f"[*] show: {e}")
            threading.Thread(target=_do, daemon=True).start()

    def _hide_window(self):
        """Cache la fenetre sans bloquer la boucle audio."""
        if self._window_visible and self._window is not None:
            self._window_visible = False
            def _do():
                try:
                    self._window.hide()
                except Exception as e:
                    log.info(f"[*] hide: {e}")
            threading.Thread(target=_do, daemon=True).start()

    # ------------------------------------------------------------------
    def toggle(self):
        """Alt+J : bascule manuel entre arriere-plan et premier plan."""
        if self._window_visible:
            self._hide_window()
            log.info("[*] Alt+J : arriere-plan.")
        else:
            self._show_window()
            log.info("[*] Alt+J : premier plan.")

    # ------------------------------------------------------------------
    def _make_image(self, awake=False):
        """Icone : anneaux concentriques facon visualiseur Nova."""
        size = 64
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # Couleurs : cyan/bleu, plus vif si eveille
        cyan = (40, 230, 255, 255) if awake else (40, 180, 230, 255)
        blue = (70, 140, 255, 255)
        c = size / 2
        # Plusieurs anneaux concentriques (cercles non remplis)
        rings = [
            (c - 4,  cyan, 2),   # exterieur
            (c - 14, blue, 2),
            (c - 22, cyan, 2),
            (c - 28, blue, 3),   # petit cercle central plein-ish
        ]
        for radius, color, width in rings:
            if radius > 0:
                d.ellipse(
                    (c - radius, c - radius, c + radius, c + radius),
                    outline=color, width=width,
                )
        # point central
        d.ellipse((c - 3, c - 3, c + 3, c + 3), fill=cyan)
        return img

    def _update_icon(self):
        if self.icon:
            self.icon.icon = self._make_image(awake=self._awake.is_set())
            self.icon.title = f"{self.name} : ecoute" if self._awake.is_set() else f"{self.name} : veille"

    def _on_toggle(self, icon, item):
        self.toggle()

    def _on_show(self, icon, item):
        """Force l'affichage de la fenetre (clic sur l'icone systray)."""
        try:
            self._window.show()
            self._window_visible = True
            log.info("[*] Fenetre reaffichee depuis le systray.")
        except Exception as e:
            log.info(f"[*] show: {e}")

    def _on_quit(self, icon, item):
        log.info("[*] Fermeture...")
        self._stop.set()
        self._awake.clear()
        try:
            keyboard.remove_all_hotkeys()
        except Exception:
            pass
        icon.stop()
        try:
            self._window.destroy()
        except Exception:
            pass

    def _build_menu(self):
        return pystray.Menu(
            # default=True : declenche par clic gauche sur l'icone
            pystray.MenuItem(f"Afficher {self.name}", self._on_show, default=True),
            pystray.MenuItem(f"Afficher / Masquer ({self.hotkey})", self._on_toggle),
            pystray.MenuItem("Quitter", self._on_quit),
        )

    # ------------------------------------------------------------------
    def run(self):
        import webview

        # 1. Raccourcis globaux (thread)
        def hotkey_thread():
            for combo, action, libelle in (
                (self.hotkey, self.toggle, "afficher/masquer"),
                (self.wake_hotkey, self.toggle_awake, "reveiller/endormir"),
                (self.cancel_hotkey, self._cancel, "couper la parole"),
            ):
                if not combo:
                    continue
                try:
                    keyboard.add_hotkey(combo, action)
                    log.info(f"[HOTKEY] {combo.upper()} : {libelle}")
                except Exception as e:
                    log.info(f"[HOTKEY] Raccourci '{combo}' refuse ({e}), ignore.")
            keyboard.wait()
        threading.Thread(target=hotkey_thread, daemon=True).start()

        # 2. Boucle audio principale (thread)
        threading.Thread(target=self._main_loop, daemon=True).start()

        # 2b. Boucle de proactivite (rappels d'agenda) en arriere-plan
        threading.Thread(target=self._proactivity_loop, daemon=True).start()

        # 3. Icone systray (thread)
        self.icon = pystray.Icon(
            "jarvis",
            icon=self._make_image(awake=False),
            title=f"{self.name} : veille",
            menu=self._build_menu(),
        )
        threading.Thread(target=self.icon.run, daemon=True).start()

        log.info("=" * 55)
        log.info(f" {self.name.upper()} - interface + arriere-plan")
        log.info(f" Wake word : 'Hey {self.name}'  |  Raccourci : {self.hotkey.upper()}")
        log.info("=" * 55)

        # 4. Fenetre de l'interface (DOIT etre dans le thread principal)
        index_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "index.html")

        # Genere le fichier icone (cercle concentrique) pour la barre des taches.
        # Windows exige le format .ico (multi-tailles).
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "nova_icon.ico")
        try:
            base = self._make_image(awake=False).resize((256, 256))
            base.save(icon_path, format="ICO",
                      sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        except Exception as e:
            log.info(f"[ICON] Impossible de generer l'icone : {e}")
            icon_path = None

        win_kwargs = dict(
            width=1280, height=800,
            background_color="#02060a",
            frameless=True,
            easy_drag=True,   # permet de deplacer la fenetre en attrapant les zones vides
        )

        # API exposee a l'interface pour les boutons fenetre
        agent_self = self
        class WindowApi:
            def minimize(self):
                # "Reduire" = cacher en arriere-plan (coherent avec Alt+J)
                try:
                    agent_self._window.hide()
                    agent_self._window_visible = False
                except Exception as e: log.info(f"[WIN] hide: {e}")
            def toggle_fullscreen(self):
                try: agent_self._window.toggle_fullscreen()
                except Exception as e: log.info(f"[WIN] fullscreen: {e}")
            def close(self):
                try: agent_self._window.destroy()
                except Exception as e: log.info(f"[WIN] close: {e}")
            def toggle_mute(self):
                try: agent_self.toggle_mute()
                except Exception as e: log.info(f"[WIN] mute: {e}")
            def panel_action(self, action, ids):
                """Bouton d'un panneau -> execution directe de l'outil.

                Le meme outil reste appelable a la voix : les deux chemins
                aboutissent au meme code, il n'y a pas de logique en double.
                """
                return agent_self.panel_action(action, ids)

            def get_settings(self):
                return agent_self.get_settings()
            def save_settings(self, payload):
                return agent_self.save_settings(payload)

        window = webview.create_window(self.name, index_path, js_api=WindowApi(), **win_kwargs)
        self._window = window
        ui.attach(window)

        def on_start():
            ui.set_state("EN VEILLE")
            ui.add_message("nova", f"Bonjour, je suis {self.name}. Dites « Hey {self.name} » pour me parler.")
            if self._start_hidden:
                try:
                    self._window.hide()
                    self._window_visible = False
                    log.info("[*] Demarrage en arriere-plan (fenetre cachee).")
                except Exception as e:
                    log.info(f"[*] hide au demarrage : {e}")
            # Pas de speech au demarrage : Nova reste silencieuse en veille

        # Lance l'interface. L'icone (barre des taches) est passee si dispo.
        start_kwargs = {}
        if icon_path:
            start_kwargs["icon"] = icon_path
        try:
            webview.start(on_start, **start_kwargs)
        except TypeError:
            # Certaines versions de pywebview n'acceptent pas 'icon' : on relance sans
            webview.start(on_start)

        self._fermeture_propre()

    def _fermeture_propre(self):
        """Dernier passage avant la fin de Python (croix de la fenetre ou systray).

        La parole est coupee ICI : a la sortie, phonemizer libere la DLL espeak
        (atexit) alors que le thread de lecture synthetise encore. C'etait la
        cause des « access violation writing 0x...04E0 » de nova.log, et Nova
        parlait encore 22 s apres sa fermeture (25/10, 21:48). On n'appelle pas
        _cancel() : il ecrit dans la fenetre, deja detruite.
        """
        self._stop.set()
        self._awake.clear()
        self._cancel_current = True
        try:
            self.speaker.interrupt()
        except Exception:
            pass
        try:
            self.icon.stop()
        except Exception:
            pass


def main():
    try:
        Jarvis().run()
    except KeyboardInterrupt:
        log.info("\n[*] Arret.")
        sys.exit(0)


if __name__ == "__main__":
    main()