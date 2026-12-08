"""
Transcription audio -> texte avec faster-whisper.

Point delicat gere ici : sous Windows, faster-whisper (via ctranslate2) a besoin
des DLL NVIDIA (cuBLAS, cuDNN). On les installe via pip (nvidia-cublas-cu12,
nvidia-cudnn-cu12) et on ajoute leurs dossiers au chemin de recherche des DLL
AVANT d'importer faster_whisper. C'est la cause n°1 d'echec sous Windows.

Note : nvidia est un paquet "namespace" dont __file__ est None.
On importe donc directement chaque sous-paquet pour recuperer son chemin.
"""

from core.nvidia_dll import add_nvidia_dll_dirs


import logging

log = logging.getLogger(__name__)


class Transcriber:
    def __init__(self, cfg):
        """cfg = dictionnaire stt: {model, language, device, compute_type}"""
        add_nvidia_dll_dirs()

        # Import retarde APRES l'ajout des DLL
        from faster_whisper import WhisperModel

        self.language = cfg.get("language") or None
        # Biais de vocabulaire : liste de mots frequents (nom de l'agent, apps,
        # dossiers, prenom) qui oriente Whisper -> wake word et noms bien mieux
        # reconnus. Configurable via stt.initial_prompt.
        self.initial_prompt = cfg.get("initial_prompt") or None
        device = cfg.get("device", "cuda")
        compute_type = cfg.get("compute_type", "float16")

        # Reduction de bruit optionnelle (avant transcription) : stt.denoise
        self._denoise = bool(cfg.get("denoise", False))

        def _load(name):
            try:
                return WhisperModel(name, device=device, compute_type=compute_type)
            except Exception as e:
                log.info(f"[STT] Echec de '{name}' sur {device} ({e}). Repli CPU int8...")
                return WhisperModel(name, device="cpu", compute_type="int8")

        log.info(f"[STT] Chargement du modele '{cfg['model']}' sur {device} ({compute_type})...")
        log.info("[STT] (le 1er lancement telecharge le modele, sois patient)")
        self.model = _load(cfg["model"])

        # STT A DEUX VITESSES : un modele leger et rapide pour la VEILLE (detecter
        # le wake word ne demande pas la precision du large-v3-turbo), le gros modele pour
        # la conversation. Configurable via stt.wake_model ; vide = meme modele partout.
        self.wake_model = None
        wake_name = cfg.get("wake_model") or ""
        if wake_name and wake_name != cfg["model"]:
            log.info(f"[STT] Chargement du modele de veille rapide '{wake_name}'...")
            try:
                self.wake_model = _load(wake_name)
            except Exception as e:
                log.info(f"[STT] Modele de veille indisponible ({e}), on utilisera le principal.")
        log.info("[STT] Pret.")

    def _apply_denoise(self, audio):
        """Reduit le bruit de fond (best-effort). Sans effet si noisereduce absent."""
        try:
            import noisereduce as nr
            import numpy as np
            return nr.reduce_noise(y=np.asarray(audio, dtype="float32"),
                                   sr=16000, stationary=True).astype("float32")
        except Exception:
            return audio

    def transcribe(self, audio, fast: bool = False):
        """audio : numpy float32 mono 16 kHz. Renvoie le texte transcrit (str).
        fast=True : utilise le modele de veille rapide s'il est charge (pour le wake word)."""
        import time
        t0 = time.time()
        if self._denoise:
            audio = self._apply_denoise(audio)
        model = self.wake_model if (fast and self.wake_model is not None) else self.model
        # En veille, beam 1 pour aller vite. Mais le biais de vocabulaire RESTE
        # actif : sans lui, « Nova » dit depuis le fond de la piece n'etait reconnu
        # que 2 fois sur 6 (Whisper entendait « au revoir », « nouveau »), 6 sur 6
        # avec — sans nouveau faux declenchement sur le bruit ni sur d'autres voix.
        # Mesure : essai_alkove.py --reel, sur les enregistrements de l'utilisateur.
        segments, info = model.transcribe(
            audio,
            language=self.language,
            beam_size=1 if fast else 5,
            vad_filter=False,  # on a deja notre propre VAD en amont
            initial_prompt=self.initial_prompt,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        tag = "veille" if (fast and self.wake_model is not None) else "conversation"
        log.info(f"[STT] transcrit en {time.time() - t0:.1f}s ({len(text)} car., {tag})")
        return text