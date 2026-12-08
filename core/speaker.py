"""
Synthese vocale (Text-to-Speech), backend interchangeable.

Backends disponibles :
  - "pyttsx3" : voix systeme Windows (rapide, robuste, qualite moyenne)
  - "kokoro"  : voix neuronale de qualite (ONNX, tourne sur GPU/CPU)

Architecture prete pour une voix custom future (XTTS/clonage) :
  il suffira d'ajouter une classe XTTSSpeaker et un cas dans make_speaker().

--- Kokoro : fichiers requis ---
Telecharge ces 2 fichiers et place-les dans le dossier du projet :
  kokoro-v1.0.onnx  et  voices-v1.0.bin
(liens dans le README / instructions)
"""

import os
import threading


import logging

log = logging.getLogger(__name__)

# espeak-ng (phonemes de Kokoro, appele via ctypes) repose sur des variables
# globales : il n'est pas fait pour deux appels simultanes. Or deux threads
# peuvent synthetiser en meme temps : le lecteur de flux, et say() appele par
# une confirmation vocale ou un bouton de panneau pendant une reponse.
# Verrou de MODULE : l'instance espeak est partagee par tout le processus.
_VERROU_ESPEAK = threading.Lock()


def _reinitialise_espeak():
    """Jette l'instance espeak-ng en cache : le prochain appel en charge une neuve.

    Scenario reel (nova.log) : « access violation writing 0x...04E0 » dans
    espeak-ng, puis CHAQUE phrase suivante echoue de la meme facon. phonemizer
    garde une seule instance en cache (_PHONEMIZER_CACHE), et une violation
    d'acces laisse ses globales corrompues. Une instance neuve = une copie neuve
    de la DLL, avec des globales propres. L'ancienne reste chargee (quelques
    centaines de Ko) : sous Windows, phonemizer ne la libere qu'a la sortie.
    """
    try:
        import importlib
        importlib.import_module("phonemizer.phonemize")._PHONEMIZER_CACHE.clear()
        return True
    except Exception as e:
        log.info(f"[TTS] Reinitialisation d'espeak-ng impossible : {e}")
        return False


def _precharge_dll_cuda():
    """Prepare les DLL dont depend le GPU d'onnxruntime : celles de TORCH.

    Le venv contient trois cuDNN : 9.10 (ctranslate2), 9.1 (torch), 9.23 (paquet
    nvidia). Ils ne se melangent pas : charger le 9.23 pour onnxruntime, puis
    importer torch (embeddings) a casse torch, « procedure introuvable » dans
    torch/lib/cudnn_cnn64_9.dll (verifie). En prenant le jeu de torch, torch le
    retrouve deja charge plus tard, et Whisper fonctionne comme avant.

    Deux contraintes verifiees :
    - onnxruntime ignore os.add_dll_directory (« depends on cublasLt64_12.dll
      which is missing ») : on precharge par CHEMIN COMPLET, une DLL deja
      chargee etant reprise par son nom ;
    - cuDNN 9 charge ses sous-bibliotheques par le PATH : sans torch/lib dans le
      PATH, le processus s'arrete net a la 1re synthese (« Cannot load symbol
      cudnnCreate »), sans exception rattrapable.
    Sans torch, rien n'est prepare et onnxruntime retombe sur le CPU.
    """
    import ctypes
    import importlib.util
    try:
        spec = importlib.util.find_spec("torch")        # sans importer torch (lourd)
    except (ImportError, ValueError):
        return
    if spec is None or not spec.origin:
        return
    lib = os.path.join(os.path.dirname(spec.origin), "lib")
    if not os.path.isdir(lib):
        return
    if lib not in os.environ.get("PATH", ""):
        os.environ["PATH"] = lib + os.pathsep + os.environ.get("PATH", "")
    # cublasLt avant cublas : cublas en depend.
    for nom in ("cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll",
                "cufft64_11.dll", "cudnn64_9.dll"):
        chemin = os.path.join(lib, nom)
        if os.path.exists(chemin):
            try:
                ctypes.WinDLL(chemin)
            except OSError as e:
                log.info(f"[TTS] {nom} non charge ({e}).")


def _kokoro_gpu(Kokoro, model_path, voices_path):
    """Kokoro sur le GPU si onnxruntime-gpu est installe, sinon None (CPU).

    Banc d'essai (RTX 4080 Laptop, 8 phrases de Nova) : mediane 1,42 s par
    phrase sur CPU, 0,37 s sur GPU — la voix demarre ~1 s plus tot a chaque
    reponse. Cout : ~600 Mo de VRAM dans Nova (le contexte CUDA y est deja).
    Reglages mesures : cuDNN HEURISTIC (chaque phrase a une longueur nouvelle,
    la recherche EXHAUSTIVE n'apporte rien) et arene kSameAsRequested (meme
    vitesse, ~400 Mo de VRAM en moins).
    """
    try:
        import onnxruntime as ort
        if "CUDAExecutionProvider" not in ort.get_available_providers():
            return None                                   # onnxruntime CPU installe
        _precharge_dll_cuda()
        sess = ort.InferenceSession(model_path, providers=[
            ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC",
                                       "arena_extend_strategy": "kSameAsRequested"}),
            "CPUExecutionProvider"])
        if sess.get_providers()[0] != "CUDAExecutionProvider":
            # DLL CUDA introuvables : onnxruntime a silencieusement pris le CPU.
            log.info("[TTS] GPU indisponible pour Kokoro (DLL CUDA ?) : CPU.")
            return None
        log.info("[TTS] Kokoro sur GPU (CUDA).")
        return Kokoro.from_session(sess, voices_path)
    except Exception as e:
        log.info(f"[TTS] Kokoro sur GPU impossible ({e}) : CPU.")
        return None


class BaseSpeaker:
    def say(self, text):
        raise NotImplementedError

    def set_level_callback(self, callback):
        """Par defaut : ignore (seul Kokoro gere le niveau audio temps reel)."""
        pass

    def interrupt(self):
        """Coupe la synthese/lecture en cours. No-op par defaut (redefini par Kokoro)."""
        pass


# ---------------------------------------------------------------------------
# Backend 1 : pyttsx3 (voix Windows)
# ---------------------------------------------------------------------------
class Pyttsx3Speaker(BaseSpeaker):
    def __init__(self, cfg):
        self._rate = cfg.get("rate", 175)
        self._wanted_voice = (cfg.get("voice") or "").strip().lower()
        self._voice_id = self._resolve_voice()
        log.info(f"[TTS] pyttsx3 pret (voix: {self._voice_id or 'systeme par defaut'}).")

    def _resolve_voice(self):
        import pyttsx3
        engine = pyttsx3.init()
        voices = engine.getProperty("voices")
        chosen = None
        if self._wanted_voice:
            for v in voices:
                if self._wanted_voice in v.id.lower() or self._wanted_voice in (v.name or "").lower():
                    chosen = v.id
                    break
        if chosen is None:
            for v in voices:
                meta = (v.id + " " + (v.name or "")).lower()
                if "fr" in meta or "french" in meta or "france" in meta:
                    chosen = v.id
                    break
        engine.stop()
        del engine
        return chosen

    def say(self, text):
        if not text:
            return
        import pyttsx3
        engine = pyttsx3.init()
        engine.setProperty("rate", self._rate)
        if self._voice_id:
            engine.setProperty("voice", self._voice_id)
        engine.say(text)
        engine.runAndWait()
        engine.stop()
        del engine


# ---------------------------------------------------------------------------
# Backend 2 : Kokoro (voix neuronale ONNX)
# ---------------------------------------------------------------------------
class KokoroSpeaker(BaseSpeaker):
    def __init__(self, cfg):
        from kokoro_onnx import Kokoro
        import sounddevice as sd  # noqa: pour lecture audio
        self._sd = sd

        # Chemins des fichiers modele (par defaut a la racine du projet)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        model_path  = cfg.get("kokoro_model", os.path.join(root, "kokoro-v1.0.onnx"))
        voices_path = cfg.get("kokoro_voices", os.path.join(root, "voices-v1.0.bin"))

        if not os.path.exists(model_path) or not os.path.exists(voices_path):
            raise FileNotFoundError(
                f"Fichiers Kokoro introuvables.\n"
                f"  Attendu : {model_path}\n  et : {voices_path}\n"
                f"  Telecharge-les (voir README) et place-les a la racine du projet."
            )

        # Voix : ff_siwis = voix francaise. speed reglable.
        self._voice = cfg.get("voice") or "ff_siwis"
        self._speed = cfg.get("kokoro_speed", 1.0)
        self._lang  = cfg.get("kokoro_lang", "fr-fr")

        # Corrections de prononciation
        self._pron_fixes = cfg.get("pronunciation", {}) or {}

        # Effets audio post-synthese : "none" | "jarvis" | "robot"
        self._effect_preset = (cfg.get("effect_preset") or "none").lower()

        log.info(f"[TTS] Chargement Kokoro (voix: {self._voice})...")
        self._kokoro = None
        if (cfg.get("device") or "auto").lower() != "cpu":
            self._kokoro = _kokoro_gpu(Kokoro, model_path, voices_path)
            if self._kokoro is not None:
                # Echauffement : la 1re synthese GPU paie l'initialisation CUDA
                # (1,3 s mesuree, contre 0,24 s ensuite). Mieux vaut au chargement
                # que sur la premiere reponse. Echec = retour au CPU.
                import time as _t
                try:
                    t0 = _t.time()
                    self._synthetise("Ready.")
                    log.info(f"[TTS] GPU echauffe en {_t.time() - t0:.1f}s.")
                except Exception as e:
                    log.info(f"[TTS] Echauffement GPU en echec ({e}) : CPU.")
                    self._kokoro = None
        if self._kokoro is None:
            self._kokoro = Kokoro(model_path, voices_path)
        effect_msg = f" + effets '{self._effect_preset}'" if self._effect_preset != "none" else ""
        log.info(f"[TTS] Kokoro pret{effect_msg}.")

    def _synthetise(self, texte):
        """kokoro.create, un appel a la fois, avec reprise apres un plantage d'espeak.

        ctypes transforme la violation d'acces native en OSError : le processus
        survit, mais l'instance espeak est corrompue. On la remplace et on
        retente UNE fois — sinon la phrase, et toutes les suivantes, etaient
        perdues. Les autres erreurs (texte trop long...) remontent telles quelles.
        """
        with _VERROU_ESPEAK:
            try:
                return self._kokoro.create(
                    texte, voice=self._voice, speed=self._speed, lang=self._lang)
            except OSError as e:
                log.info(f"[TTS] espeak-ng a plante ({e}) : instance remplacee, "
                         f"nouvel essai. Phrase : {texte[:80]!r}")
                if not _reinitialise_espeak():
                    raise
                return self._kokoro.create(
                    texte, voice=self._voice, speed=self._speed, lang=self._lang)

    def _apply_effects(self, samples, sr):
        """Effets audio legers pour une couleur 'systeme informatique' a la Jarvis.
        Le pitch shift a ete retire (trop d'artefacts avec scipy.resample).
        On garde : filtre EQ doux + leger echo court."""
        import numpy as np
        preset = self._effect_preset
        if preset == "none":
            return samples
        try:
            from scipy import signal as sg
        except ImportError:
            log.info("[TTS] scipy absent, effets desactives.")
            return samples

        # 1. Passe-haut tres doux (retire les basses frequencies pour rendu electronique)
        sos_hp = sg.butter(1, 120 / (sr / 2), btype="high", output="sos")
        samples = sg.sosfilt(sos_hp, samples).astype(np.float32)

        # 2. Presence legere (boost autour de 3kHz, discret)
        boost = 0.20 if preset == "jarvis" else 0.40
        fc = min(0.95, 3000 / (sr / 2))
        sos_pk = sg.butter(2, [max(0.01, fc * 0.65), min(0.99, fc * 1.35)],
                           btype="band", output="sos")
        samples = (samples + boost * sg.sosfilt(sos_pk, samples)).astype(np.float32)

        # 3. Echo tres court et tres leger (suggestion d'espace synthetique)
        delay_ms = 10 if preset == "jarvis" else 18
        echo_gain = 0.08 if preset == "jarvis" else 0.16
        delay_s = int(sr * delay_ms / 1000)
        echo = np.zeros_like(samples)
        echo[delay_s:] = samples[:-delay_s] * echo_gain
        samples = (samples + echo).astype(np.float32)

        # Normalisation
        peak = np.abs(samples).max()
        if peak > 0.95:
            samples = (samples * 0.95 / peak).astype(np.float32)
        return samples

    def _apply_pron_fixes(self, text):
        """Remplace les mots mal prononces par leur graphie phonetique."""
        import re
        result = text
        for word in sorted(self._pron_fixes.keys(), key=len, reverse=True):
            phonetic = self._pron_fixes[word]
            result = re.sub(rf"(?i)\b{re.escape(word)}\b", phonetic, result)
        return result

    def _clean_for_speech(self, text):
        """Texte prêt pour la synthèse vocale.

        L'implémentation vit dans core/text_utils.py, partagée avec le nettoyage
        d'affichage de agent.py (les deux étaient dupliqués à ~150 lignes de
        regex, avec des divergences).
        """
        from core.text_utils import clean_for_speech
        return clean_for_speech(text)

    def say(self, text):
        if not text:
            return
        import numpy as np, threading, time as _t
        # Drapeau d'interruption (barge-in / Echap), cree paresseusement.
        if getattr(self, "_interrupt", None) is None:
            self._interrupt = threading.Event()
        self._interrupt.clear()
        # Cache audio des phrases courtes (confirmations recurrentes) : cree paresseusement.
        if getattr(self, "_tts_cache", None) is None:
            self._tts_cache = {}
            self._tts_cache_order = []

        spoken = self._apply_pron_fixes(self._clean_for_speech(text))

        # STREAMING PAR PHRASES : on synthetise et on joue phrase par phrase.
        # La 1re phrase demarre bien plus tot -> latence percue nettement reduite
        # (on n'attend plus la synthese de TOUTE la reponse avant de parler).
        cb = getattr(self, "_level_callback", None)
        t0 = _t.time()
        first = True
        for phrase in self._split_sentences(spoken):
            if self._interrupt.is_set():
                break
            # Phrases courtes et recurrentes ("C'est fait.", "À votre écoute.") :
            # on rejoue l'audio deja synthetise -> latence quasi nulle.
            cached = self._tts_cache.get(phrase) if len(phrase) <= 80 else None
            if cached is not None:
                samples, sample_rate = cached
            else:
                try:
                    samples, sample_rate = self._synthetise(phrase)
                except Exception as e:
                    log.info(f"[TTS] Erreur Kokoro : {e}")
                    continue
                samples = self._apply_effects(np.asarray(samples, dtype=np.float32), sample_rate)
                if len(phrase) <= 80:
                    self._cache_put(phrase, (samples, sample_rate))
            if first:
                origine = "cache" if cached is not None else "synthese"
                log.info(f"[TTS] 1re phrase prete en {_t.time() - t0:.2f}s ({origine})")
                first = False
            self._play_samples(samples, sample_rate, cb)

        if cb is not None:
            try:
                cb(0.0)   # remet le visualiseur au repos
            except Exception:
                pass

    # Longueur max envoyee d'un coup a Kokoro. Au-dela, la synthese peut lever
    # une violation d'acces native (plantage du moteur ONNX) sur une phrase
    # anormalement longue ou remplie de ponctuation exotique.
    MAX_PHRASE_CHARS = 280

    def _split_sentences(self, text):
        """Decoupe le texte en phrases pour le streaming. Regroupe les fragments
        trop courts avec le suivant pour eviter une diction hachee, et coupe les
        fragments anormalement longs (protection du moteur de synthese)."""
        import re
        parts = re.split(r'(?<=[.!?…:])\s+', (text or "").strip())
        out, buf = [], ""
        for p in parts:
            if not p:
                continue
            buf = (buf + " " + p).strip() if buf else p
            if len(buf) >= 25 or p[-1:] in ".!?…":
                out.append(buf)
                buf = ""
        if buf:
            out.append(buf)
        out = out or ([text] if text else [])
        return [m for phrase in out for m in self._cap_length(phrase)]

    def _cap_length(self, phrase):
        """Coupe une phrase trop longue sur une virgule ou un espace."""
        if len(phrase) <= self.MAX_PHRASE_CHARS:
            return [phrase]
        morceaux, reste = [], phrase
        while len(reste) > self.MAX_PHRASE_CHARS:
            fenetre = reste[:self.MAX_PHRASE_CHARS]
            coupe = max(fenetre.rfind(", "), fenetre.rfind(" ; "), fenetre.rfind(" "))
            if coupe <= 0:
                coupe = self.MAX_PHRASE_CHARS
            morceaux.append(reste[:coupe].strip())
            reste = reste[coupe:].strip()
        if reste:
            morceaux.append(reste)
        return [m for m in morceaux if m]

    def _play_samples(self, samples, sample_rate, cb):
        """Joue un segment audio. Si un callback de niveau est defini, anime le
        visualiseur en temps reel (RMS par blocs de 40 ms) sur la VRAIE voix."""
        import numpy as np, threading, time as _t
        if cb is not None:
            block = int(sample_rate * 0.04)  # fenetre RMS 40 ms
            self._sd.play(samples, sample_rate)
            levels = []
            for i in range(0, len(samples), block):
                seg = samples[i:i + block]
                rms = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
                levels.append(min(1.0, rms * 5.0))

            def _push_levels():
                for lvl in levels:
                    if getattr(self, "_interrupt", None) is not None and self._interrupt.is_set():
                        break
                    try:
                        cb(lvl)
                    except Exception:
                        pass
                    _t.sleep(0.04)

            threading.Thread(target=_push_levels, daemon=True).start()
            self._sd.wait()
        else:
            self._sd.play(samples, sample_rate)
            self._sd.wait()

    def set_level_callback(self, callback):
        """Definit une fonction appelee avec le niveau audio (0..1) pendant la parole."""
        self._level_callback = callback

    def _cache_put(self, phrase, value, cap=48):
        """Ajoute un audio au cache des phrases courtes, avec plafond FIFO."""
        self._tts_cache[phrase] = value
        self._tts_cache_order.append(phrase)
        while len(self._tts_cache_order) > cap:
            vieux = self._tts_cache_order.pop(0)
            self._tts_cache.pop(vieux, None)

    def interrupt(self):
        """Coupe immediatement la synthese en cours (barge-in / Echap)."""
        if getattr(self, "_interrupt", None) is not None:
            self._interrupt.set()
        try:
            self._sd.stop()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # PRE-SYNTHESE PIPELINE : on parle les phrases DES qu'elles arrivent (pendant
    # que le LLM genere encore la suite). Reduit fortement le delai avant la voix.
    # ------------------------------------------------------------------
    def speak_stream_start(self):
        """Demarre un thread lecteur qui parle les phrases fournies par feed()."""
        import threading
        import queue as _queue
        if getattr(self, "_interrupt", None) is None:
            self._interrupt = threading.Event()
        self._interrupt.clear()
        if getattr(self, "_tts_cache", None) is None:
            self._tts_cache = {}
            self._tts_cache_order = []
        self._stream_buf = ""
        self._stream_queue = _queue.Queue()
        cb = getattr(self, "_level_callback", None)
        self._player_thread = threading.Thread(target=self._stream_player, args=(cb,), daemon=True)
        self._player_thread.start()

    def speak_stream_feed(self, text):
        """Ajoute du texte au flux ; les phrases COMPLETES sont mises en lecture."""
        import re
        self._stream_buf += (text or "")
        # Extrait chaque phrase terminee par . ! ? … : (garde le reste en tampon)
        while True:
            m = re.search(r'(.+?[.!?…:])(\s+|$)', self._stream_buf, re.DOTALL)
            if not m:
                break
            sentence = m.group(1).strip()
            self._stream_buf = self._stream_buf[m.end():]
            if sentence:
                self._stream_queue.put(sentence)

    def speak_stream_end(self):
        """Vide le tampon restant, signale la fin et ATTEND la fin de lecture."""
        rest = (self._stream_buf or "").strip()
        self._stream_buf = ""
        if rest and not self._interrupt.is_set():
            self._stream_queue.put(rest)
        self._stream_queue.put(None)   # sentinelle de fin
        th = getattr(self, "_player_thread", None)
        if th is not None:
            th.join()

    def _stream_player(self, cb):
        """Thread lecteur : synthetise + joue chaque phrase de la file, en ordre."""
        import numpy as np
        import queue as _queue
        while True:
            if self._interrupt.is_set():
                break
            try:
                sentence = self._stream_queue.get(timeout=0.2)
            except _queue.Empty:
                continue
            if sentence is None:
                break
            if self._interrupt.is_set():
                break
            spoken = self._apply_pron_fixes(self._clean_for_speech(sentence))
            if not spoken.strip():
                continue
            cached = self._tts_cache.get(spoken) if len(spoken) <= 80 else None
            if cached is not None:
                samples, sample_rate = cached
            else:
                try:
                    samples, sample_rate = self._synthetise(spoken)
                except Exception as e:
                    log.info(f"[TTS] Erreur Kokoro (pipeline) : {e}")
                    continue
                samples = self._apply_effects(np.asarray(samples, dtype=np.float32), sample_rate)
                if len(spoken) <= 80:
                    self._cache_put(spoken, (samples, sample_rate))
            self._play_samples(samples, sample_rate, cb)
        if cb is not None:
            try:
                cb(0.0)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Fabrique
# ---------------------------------------------------------------------------
def make_speaker(cfg):
    backend = (cfg.get("backend") or "pyttsx3").lower()
    if backend == "pyttsx3":
        return Pyttsx3Speaker(cfg)
    if backend == "kokoro":
        return KokoroSpeaker(cfg)
    raise ValueError(f"Backend TTS inconnu : {backend}")


def list_voices():
    import pyttsx3
    engine = pyttsx3.init()
    for i, v in enumerate(engine.getProperty("voices")):
        log.info(f"{i}. nom='{v.name}'  id='{v.id}'")


if __name__ == "__main__":
    list_voices()