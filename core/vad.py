"""
vad.py — Détection de parole neuronale (Silero VAD) pour Nova.

Implémentation 100% ONNX Runtime : AUCUNE dépendance à torch ou torchaudio.
C'est volontaire — torchaudio entre en conflit avec l'injection de DLL NVIDIA
de faster-whisper sur Windows.

Dépendances : onnxruntime, numpy
Modèle      : silero_vad.onnx (~2 Mo, à placer à côté de ce fichier)
"""

from __future__ import annotations

import logging
from collections import deque
from pathlib import Path

import numpy as np

try:
    import onnxruntime as ort
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "onnxruntime est requis pour le VAD Silero. "
        "Installe-le avec : pip install onnxruntime"
    ) from exc

log = logging.getLogger(__name__)

# Silero VAD v5+ impose une taille de fenêtre fixe.
SAMPLE_RATE = 16000
WINDOW_SAMPLES = 512               # 32 ms à 16 kHz — NE PAS CHANGER
CONTEXT_SAMPLES = 64               # contexte prefixe exige par Silero (16 kHz)
WINDOW_MS = WINDOW_SAMPLES / SAMPLE_RATE * 1000  # 32.0


class SileroVAD:
    """Wrapper bas niveau autour du modèle ONNX Silero.

    Expose une seule méthode utile : `probability(chunk)` qui renvoie la
    probabilité (0.0 à 1.0) que la fenêtre de 512 échantillons contienne
    de la parole humaine.
    """

    def __init__(self, model_path: str | Path | None = None, num_threads: int = 1):
        if model_path is None:
            model_path = Path(__file__).with_name("silero_vad.onnx")
        model_path = Path(model_path)

        if not model_path.exists():
            raise FileNotFoundError(
                f"Modèle Silero introuvable : {model_path}\n"
                "Récupère silero_vad.onnx (voir les instructions d'installation)."
            )

        opts = ort.SessionOptions()
        # Le VAD est minuscule : 1 thread suffit et évite de voler du CPU
        # aux threads audio, ce qui est critique pour la stabilité WASAPI.
        opts.inter_op_num_threads = num_threads
        opts.intra_op_num_threads = num_threads
        opts.log_severity_level = 3  # silence les warnings ONNX au démarrage

        self._session = ort.InferenceSession(
            str(model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],  # CPU : ~0.5 ms/fenêtre, inutile de charger le GPU
        )
        self._sr = np.array(SAMPLE_RATE, dtype=np.int64)
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        # Silero prefixe 64 echantillons de "contexte" (la fin de la fenetre
        # precedente) a chaque fenetre de 512 -> l'entree reelle du modele fait
        # 576 echantillons. SANS ce contexte, le modele tourne mais renvoie du
        # quasi-zero pour TOUT, parole comprise. Le contexte est maintenu d'un
        # appel a l'autre.
        self._context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)
        log.info("Silero VAD chargé (%s)", model_path.name)

    def reset(self) -> None:
        """Remet à zéro l'état LSTM ET le contexte. À appeler entre deux énoncés."""
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)

    def probability(self, chunk: np.ndarray) -> float:
        """Probabilité de parole pour une fenêtre de 512 échantillons.

        Accepte du int16 (converti automatiquement) ou du float32 dans [-1, 1].
        """
        if chunk.dtype == np.int16:
            audio = chunk.astype(np.float32) / 32768.0
        elif chunk.dtype == np.float32:
            audio = chunk
        else:
            audio = chunk.astype(np.float32)

        if audio.ndim > 1:
            audio = audio.reshape(-1)

        if len(audio) != WINDOW_SAMPLES:
            raise ValueError(
                f"Silero exige exactement {WINDOW_SAMPLES} échantillons, "
                f"reçu {len(audio)}. Utilise UtteranceDetector qui gère le "
                f"redécoupage automatiquement."
            )

        # Prefixe les 64 echantillons de contexte -> entree de 576 echantillons,
        # comme le fait le wrapper officiel Silero. Indispensable, sinon proba ~0.
        x = np.concatenate([self._context, audio.reshape(1, -1)], axis=1)

        out, self._state = self._session.run(
            None,
            {
                "input": x,
                "state": self._state,
                "sr": self._sr,
            },
        )
        # Memorise la fin de la fenetre courante comme contexte de la suivante.
        self._context = x[:, -CONTEXT_SAMPLES:]
        return float(out[0][0])


class UtteranceDetector:
    """Machine à états qui décide quand une phrase commence et se termine.

    C'est la couche qui remplace ton seuil de silence brut. Elle gère :
      - le redécoupage en fenêtres de 512 quelle que soit la taille des
        chunks fournis par sounddevice ;
      - un pré-buffer, pour ne pas couper la première syllabe ;
      - une durée minimale de parole, qui filtre les claquements de porte ;
      - un « hangover » : le silence n'est validé qu'après N ms consécutives,
        ce qui laisse passer les hésitations (« euh… ouvre… le fichier »).

    Usage :
        det = UtteranceDetector()
        for chunk in flux_micro:
            evt = det.feed(chunk)
            if evt == "start":  ...
            elif evt == "end":  audio = det.get_utterance()
    """

    def __init__(
        self,
        vad: SileroVAD | None = None,
        *,
        threshold: float = 0.5,
        threshold_release: float = 0.35,
        silence_ms: int = 700,
        min_speech_ms: int = 250,
        pre_roll_ms: int = 300,
        max_utterance_ms: int = 20000,
    ):
        self.vad = vad or SileroVAD()
        self.threshold = threshold
        # Hystérésis : on entre en parole à 0.5, on n'en sort qu'en dessous
        # de 0.35. Évite le clignotement start/end sur les sons ambigus.
        self.threshold_release = threshold_release

        self._silence_windows = max(1, int(silence_ms / WINDOW_MS))
        self._min_speech_windows = max(1, int(min_speech_ms / WINDOW_MS))
        self._max_windows = int(max_utterance_ms / WINDOW_MS)

        pre_roll_windows = max(1, int(pre_roll_ms / WINDOW_MS))
        self._pre_roll: deque[np.ndarray] = deque(maxlen=pre_roll_windows)

        self._residual = np.empty(0, dtype=np.int16)
        self._reset_state()

    def _reset_state(self) -> None:
        self._in_speech = False
        self._finished = False
        self._speech_windows = 0
        self._silence_run = 0
        self._frames: list[np.ndarray] = []
        self._pre_roll.clear()
        self.vad.reset()

    def reset(self) -> None:
        """À appeler quand Nova reprend l'écoute (après avoir parlé)."""
        self._residual = np.empty(0, dtype=np.int16)
        self._reset_state()

    def feed(self, chunk: np.ndarray) -> str | None:
        """Injecte un chunk audio de taille quelconque.

        Renvoie "start" au début d'une phrase, "end" à la fin, sinon None.
        """
        # Un énoncé est terminé mais pas encore récupéré : on ignore tout
        # jusqu'à l'appel de get_utterance(). Sans ce verrou, chaque chunk
        # suivant ré-émettrait "end" en boucle.
        if self._finished:
            return None

        if chunk.dtype != np.int16:
            chunk = (np.clip(chunk, -1.0, 1.0) * 32767).astype(np.int16)
        if chunk.ndim > 1:
            chunk = chunk.reshape(-1)

        # Recolle avec ce qui restait du chunk précédent, puis découpe en 512.
        buf = np.concatenate([self._residual, chunk]) if self._residual.size else chunk
        n_windows = len(buf) // WINDOW_SAMPLES
        self._residual = buf[n_windows * WINDOW_SAMPLES:].copy()

        event = None
        for i in range(n_windows):
            window = buf[i * WINDOW_SAMPLES:(i + 1) * WINDOW_SAMPLES]
            result = self._process_window(window)
            if result is not None:
                event = result
                if result == "end":
                    break
        return event

    def _process_window(self, window: np.ndarray) -> str | None:
        prob = self.vad.probability(window)

        if not self._in_speech:
            self._pre_roll.append(window)
            if prob >= self.threshold:
                self._in_speech = True
                self._speech_windows = 1
                self._silence_run = 0
                # On repart du pré-buffer pour récupérer l'attaque du mot.
                self._frames = list(self._pre_roll)
                return "start"
            return None

        self._frames.append(window)

        if prob >= self.threshold_release:
            self._speech_windows += 1
            self._silence_run = 0
        else:
            self._silence_run += 1

        if self._silence_run >= self._silence_windows:
            if self._speech_windows >= self._min_speech_windows:
                self._finished = True
                return "end"
            # Trop court pour être de la parole : bruit parasite, on repart.
            log.debug("Énoncé ignoré (trop court : %d fenêtres)", self._speech_windows)
            self._reset_state()
            return None

        if len(self._frames) >= self._max_windows:
            log.warning("Durée max d'énoncé atteinte, coupure forcée")
            self._finished = True
            return "end"

        return None

    def get_utterance(self) -> np.ndarray:
        """Renvoie l'audio int16 complet du dernier énoncé, puis réarme."""
        audio = (
            np.concatenate(self._frames)
            if self._frames
            else np.empty(0, dtype=np.int16)
        )
        self._reset_state()
        return audio

    @property
    def is_speaking(self) -> bool:
        return self._in_speech

    @property
    def current_duration_ms(self) -> float:
        return len(self._frames) * WINDOW_MS