"""
Capture micro + detection de parole (VAD neuronal Silero).

ARCHITECTURE (ne jamais casser) :
  - UN SEUL InputStream ouvert en permanence au demarrage. Evite les conflits
    WASAPI Windows qui renvoient des buffers de zeros quand on reouvre le micro
    juste apres sd.play(). Les chunks arrivent dans une Queue thread-safe ;
    record_utterance() les lit sans jamais reouvrir le device.

  - FLAG MUTE : pendant que Nova parle, on met le listener en sourdine
    (set_muted(True)). Le callback jette alors les chunks a la source : ils
    n'entrent meme pas dans la Queue. Nova ne peut donc pas s'entendre parler
    ni se reveiller sur sa propre voix / sa lecture de fichier.

  - VAD : detection de fin de phrase par Silero (via core.vad.UtteranceDetector),
    100% ONNX, sans torch/torchaudio (conflit DLL avec faster-whisper).
"""

import queue
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd

from core.vad import SileroVAD, UtteranceDetector

SAMPLE_RATE = 16000
FRAME       = 512   # taille de bloc imposee par Silero a 16 kHz (32 ms)


import logging

log = logging.getLogger(__name__)


class Listener:
    def __init__(self, vad_cfg, mic_cfg=None):
        vad_cfg = vad_cfg or {}

        # --- Selection du micro (robuste aux reindexations PortAudio) ---
        mic_cfg = mic_cfg or {}
        self._device = self._resolve_device(mic_cfg)

        if self._device is not None:
            info = sd.query_devices(self._device)
            self._channels = min(info["max_input_channels"], 2)
            log.info(f"[MIC] Micro selectionne : [{self._device}] {info['name']} ({self._channels}ch)")
        else:
            info = sd.query_devices(kind="input")
            self._channels = min(info["max_input_channels"], 2)
            log.info(f"[MIC] Micro par defaut  : {info['name']} ({self._channels}ch)")

        # --- VAD Silero + machine a etats de fin de phrase ---
        log.info("[VAD] Chargement de Silero VAD (ONNX)...")
        vad = SileroVAD()  # charge silero_vad.onnx a cote de core/vad.py
        self._detector = UtteranceDetector(
            vad,
            threshold=vad_cfg.get("threshold", 0.5),
            threshold_release=vad_cfg.get("threshold_release", 0.35),
            silence_ms=vad_cfg.get("silence_ms", 700),
            min_speech_ms=vad_cfg.get("min_speech_ms", 250),
            pre_roll_ms=vad_cfg.get("pre_roll_ms", 300),
            max_utterance_ms=vad_cfg.get("max_utterance_ms", 20000),
        )
        log.info("[VAD] Pret.")

        # --- Etat interne ---
        self._q = queue.Queue()
        self._muted = threading.Event()   # set = on jette l'audio entrant
        # Un SEUL lecteur de la Queue a la fois. Deux consommateurs simultanes
        # (ex: une confirmation vocale encore en cours pendant que la boucle
        # principale reprend son ecoute apres un timeout) se voleraient les
        # chunks : chacun n'entendrait qu'une phrase en morceaux.
        self._read_lock = threading.Lock()
        # Demande de priorite : une ecoute ACTIVE (record_utterance) leve ce
        # drapeau pour qu'une surveillance barge-in en cours rende la main tout
        # de suite. Sans ca : interblocage quand une confirmation vocale veut
        # lire le micro alors que le moniteur barge-in tient le verrou jusqu'a
        # la fin d'une reponse... qui attend justement cette confirmation.
        self._yield_request = threading.Event()
        self._stream = None
        # Reechantillonnage (configure a l'ouverture selon la freq native du micro)
        self._resample_ratio = 1.0        # 1.0 = pas de reechantillonnage
        self._rs_up = 1
        self._rs_down = 1
        self._rs_kernel = None            # noyau FIR de repli si scipy absent
        self._open_stream()

    # ------------------------------------------------------------------
    def _resolve_device(self, mic_cfg):
        """Choisit l'index du micro de facon ROBUSTE aux reindexations PortAudio.

        Les index numeriques bougent des qu'un peripherique audio apparait ou
        disparait (casque, Bluetooth...). On selectionne donc par NOM (stable)
        et par API (WASAPI de preference), pas par index brut.

        Priorite :
          1. Index configure, mais SEULEMENT s'il pointe vers un vrai micro
             (canaux d'entree > 0). Sinon on l'ignore (c'est peut-etre devenu
             une sortie casque, comme ton device 12).
          2. Recherche par sous-chaine de nom + preference WASAPI.
          3. Premier micro WASAPI disponible.
          4. Micro par defaut du systeme (None).
        """
        try:
            devices = sd.query_devices()
            apis = sd.query_hostapis()
        except Exception as e:
            log.info(f"[MIC] Impossible d'enumerer les peripheriques : {e}")
            return None

        def is_input(d):  return d["max_input_channels"] > 0
        def is_wasapi(d): return "WASAPI" in apis[d["hostapi"]]["name"]

        # 1. Index configure, valide seulement si c'est un vrai micro
        idx = mic_cfg.get("device", None)
        if idx is not None:
            try:
                idx = int(idx)
                if 0 <= idx < len(devices) and is_input(devices[idx]):
                    return idx
                log.info(f"[MIC] L'index {idx} n'est pas un micro valide (reindexation ?) "
                      f"-> resolution automatique par nom.")
            except (ValueError, TypeError):
                pass

        # 2. Recherche par nom + preference WASAPI
        name = (mic_cfg.get("name") or "").lower().strip()
        prefer_wasapi = mic_cfg.get("prefer_wasapi", True)
        candidates = [(i, d) for i, d in enumerate(devices) if is_input(d)]

        if name:
            named = [(i, d) for i, d in candidates if name in d["name"].lower()]
            if named:
                candidates = named
            else:
                log.info(f"[MIC] Aucun micro ne correspond au nom '{name}', recherche elargie.")

        if prefer_wasapi:
            wasapi = [(i, d) for i, d in candidates if is_wasapi(d)]
            if wasapi:
                i, d = wasapi[0]
                log.info(f"[MIC] Micro WASAPI resolu par nom : [{i}] {d['name']}")
                return i

        # 3. Premier micro correspondant (n'importe quelle API)
        if candidates:
            i, d = candidates[0]
            log.info(f"[MIC] Micro resolu : [{i}] {d['name']}")
            return i

        # 4. Defaut systeme
        return None

    # ------------------------------------------------------------------
    def _list_input_devices(self):
        """Affiche les micros disponibles (aide au diagnostic device invalide)."""
        try:
            apis = sd.query_hostapis()
            log.info("[MIC] Peripheriques d'entree disponibles :")
            for i, dev in enumerate(sd.query_devices()):
                if dev["max_input_channels"] > 0:
                    api = apis[dev["hostapi"]]["name"]
                    tag = " <- WASAPI" if "WASAPI" in api else ""
                    log.info(f"       [{i:3}] {dev['name'][:40]:40} | {dev['max_input_channels']}ch | {api}{tag}")
        except Exception as e:
            log.info(f"[MIC] (impossible de lister les peripheriques : {e})")

    def _wasapi_extra(self, device):
        """WasapiSettings(auto_convert=True) si le device est WASAPI, sinon None.

        auto_convert active la conversion interne de WASAPI (frequence + canaux)
        en mode partage : c'est ce qui permet d'ouvrir a 16 kHz un micro dont la
        frequence native est 48 kHz (sinon PaErrorCode -9997, sample rate invalide).
        """
        try:
            idx = device if device is not None else sd.default.device[0]
            info = sd.query_devices(idx)
            api = sd.query_hostapis(info["hostapi"])["name"]
            if "WASAPI" in api:
                return sd.WasapiSettings(auto_convert=True)
        except Exception:
            pass
        return None

    def _setup_resampler(self, in_rate):
        """Prepare le reechantillonnage in_rate -> 16 kHz (facteurs entiers)."""
        from math import gcd
        in_rate = int(in_rate)
        if in_rate == SAMPLE_RATE:
            self._resample_ratio = 1.0
            self._rs_up = self._rs_down = 1
            return
        g = gcd(in_rate, SAMPLE_RATE)
        self._rs_up = SAMPLE_RATE // g
        self._rs_down = in_rate // g
        self._resample_ratio = SAMPLE_RATE / float(in_rate)
        # Noyau FIR de repli (seulement si scipy indisponible)
        try:
            import scipy.signal  # noqa: F401
            self._rs_kernel = None
        except ImportError:
            # Lowpass windowed-sinc, coupure a ~7.5 kHz (sous le Nyquist 16k)
            taps = 64
            cutoff = 7500.0 / (in_rate / 2.0)          # normalise [0,1]
            n = np.arange(taps) - (taps - 1) / 2.0
            h = np.sinc(cutoff * n) * np.hamming(taps)
            self._rs_kernel = (h / h.sum()).astype(np.float32)
            log.info("[MIC] (scipy absent : reechantillonnage FIR numpy de repli)")

    def _resample_to_16k(self, mono: np.ndarray) -> np.ndarray:
        """Reechantillonne un chunk mono vers 16 kHz AVEC anti-repliement.

        Sans filtre anti-repliement, une simple decimation replie tout le
        spectre au-dessus de 8 kHz dans la bande vocale et rend la parole
        meconnaissable pour Silero (c'etait le bug : proba VAD ~ 0). On utilise
        scipy.resample_poly (filtre polyphase) ou, en repli, un FIR numpy.
        """
        if self._resample_ratio == 1.0 or mono.size == 0:
            return mono
        try:
            from scipy.signal import resample_poly
            return resample_poly(mono, self._rs_up, self._rs_down).astype(np.float32)
        except ImportError:
            # Repli : lowpass anti-repliement puis reechantillonnage lineaire
            filt = np.convolve(mono, self._rs_kernel, mode="same")
            n_out = int(round(mono.size * self._resample_ratio))
            if n_out <= 0:
                return np.empty(0, dtype=np.float32)
            xo = np.linspace(0.0, 1.0, filt.size, endpoint=False)
            xn = np.linspace(0.0, 1.0, n_out, endpoint=False)
            return np.interp(xn, xo, filt).astype(np.float32)

    def _try_open(self, device, channels, samplerate, extra):
        """Ouvre et demarre un InputStream. Renvoie le stream ou leve l'exception."""
        def _callback(indata, frames, time_info, status):
            if self._muted.is_set():
                return
            mono = indata.mean(axis=1) if indata.ndim > 1 else indata[:, 0]
            mono = mono.astype(np.float32)
            if self._resample_ratio != 1.0:
                mono = self._resample_to_16k(mono)
            self._q.put(mono.copy())

        stream = sd.InputStream(
            samplerate=samplerate,
            channels=channels,
            dtype="float32",
            blocksize=FRAME,
            device=device,
            callback=_callback,
            extra_settings=extra,
        )
        stream.start()
        return stream

    def _open_one(self, device):
        """Ouvre un device : essaie plusieurs combinaisons (canaux x frequence)
        jusqu'a ce qu'une marche. Met a jour _device / _channels / _resample_ratio."""
        extra = self._wasapi_extra(device)
        idx = device if device is not None else sd.default.device[0]
        info = sd.query_devices(idx)
        max_in = info["max_input_channels"]
        if max_in <= 0:
            raise RuntimeError("ce peripherique n'a aucun canal d'entree (c'est une sortie ?)")
        native = int(info.get("default_samplerate", 48000))

        # Combinaisons a tenter, de la meilleure a la plus permissive :
        #   canaux : 2 (ou moins) d'abord, puis le nombre natif du device
        #   rate   : 16 kHz direct d'abord, puis rate natif + resample
        channel_opts = [min(max_in, 2)]
        if max_in not in channel_opts:
            channel_opts.append(max_in)

        last_err = None
        for ch in channel_opts:
            for rate in (SAMPLE_RATE, native):
                try:
                    self._setup_resampler(rate)
                    stream = self._try_open(device, ch, rate, extra)
                    self._device, self._channels = device, ch
                    if self._resample_ratio == 1.0:
                        log.info(f"[MIC]   Ouvert a 16 kHz, {ch} canal/canaux.")
                    else:
                        log.info(f"[MIC]   Ouvert a {rate} Hz ({ch}ch), reechantillonnage "
                              f"anti-repliement -> 16 kHz.")
                    return stream
                except Exception as e:
                    last_err = e
        raise last_err

    def _open_stream(self):
        """Ouvre le flux micro persistant, avec repli sur le micro par defaut.

        Les index PortAudio ne sont pas stables et tous les devices n'acceptent
        pas 16 kHz. On tente le device configure (16 kHz puis rate natif), et en
        dernier recours le micro par defaut du systeme, sans jamais crasher.
        """
        # 1. Device configure
        if self._device is not None:
            try:
                self._stream = self._open_one(self._device)
                log.info("[MIC] Flux micro ouvert en permanence.")
                return
            except Exception as e:
                log.info(f"[MIC] Echec d'ouverture du device {self._device} : {e}")
                self._list_input_devices()
                log.info("[MIC] -> Bascule sur le micro par defaut du systeme.")

        # 2. Repli : micro par defaut
        try:
            self._stream = self._open_one(None)
            info = sd.query_devices(kind="input")
            log.info(f"[MIC] Micro par defaut ouvert : {info['name']} ({self._channels}ch).")
            log.info("[MIC] Astuce : fixe le bon index WASAPI dans config.yaml (mic: device:).")
        except Exception as e:
            log.info(f"[MIC] ECHEC : aucun micro ouvrable ({e}).")
            self._list_input_devices()
            raise

    def close(self):
        """Ferme proprement le flux (appele a l'arret de l'agent)."""
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # MUTE : appele par l'agent autour de la parole de Nova
    # ------------------------------------------------------------------
    def set_muted(self, muted: bool):
        """Active/desactive la sourdine du micro.

        A appeler AVANT sd.play() (mute=True) et APRES le delai post-parole
        (mute=False). Quand on demute, on purge la Queue : ainsi le moindre
        residu (echo, queue de reverberation) accumule pendant la transition
        est jete avant de reprendre l'ecoute.
        """
        if muted:
            self._muted.set()
        else:
            # Après un barge-in, la file contient la SUITE de ta phrase : on ne la
            # purge pas, record_utterance la reprendra derrière l'audio gardé.
            if getattr(self, "_suite", None) is None:
                self._drain_queue()
            self._muted.clear()

    def _drain_queue(self):
        """Vide la Queue de tout chunk en attente."""
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def flush(self):
        """Vide la Queue (public). Utile avant une surveillance barge-in."""
        self._drain_queue()

    def wait_for_speech(self, stop_event, threshold=0.85, min_speech_ms=400, verify=None):
        """BARGE-IN : renvoie True si une parole SOUTENUE est detectee avant que
        stop_event ne soit leve, sinon False.

        Utilise un detecteur DEDIE (etat independant du detecteur principal, qui
        lui sert a record_utterance).

        verify : callable optionnel(audio_float32_16k) -> bool. Si fourni, on ne
        renvoie True que si verify() valide l'extrait (empreinte vocale). Cela
        permet de ne reagir qu'a TA voix, meme sur haut-parleurs. Sans verify,
        best-effort : la propre voix de Nova peut faire un faux positif sur
        haut-parleurs -> casque recommande.
        """
        if getattr(self, "_barge_detector", None) is None:
            self._barge_detector = UtteranceDetector(
                SileroVAD(),
                threshold=threshold,
                threshold_release=max(0.2, threshold - 0.2),
                silence_ms=4000,
                min_speech_ms=min_speech_ms,
                pre_roll_ms=0,
                max_utterance_ms=30000,
            )
        det = self._barge_detector
        det.threshold = threshold
        det.reset()

        # Un seul lecteur de la Queue a la fois (cf. _read_lock). Si un autre
        # consommateur lit deja (confirmation vocale...), on n'insiste pas :
        # le barge-in est un confort, pas une fonction critique.
        if not self._read_lock.acquire(timeout=0.5):
            log.info("[BARGE] Micro deja en lecture ailleurs : surveillance ignoree.")
            return False
        try:
            return self._wait_for_speech_locked(det, stop_event, min_speech_ms, verify)
        finally:
            self._read_lock.release()

    def _wait_for_speech_locked(self, det, stop_event, min_speech_ms, verify):
        self._drain_queue()

        # Avec verification d'empreinte il faut un peu plus d'audio pour etre fiable.
        trigger_ms = min_speech_ms if verify is None else max(min_speech_ms, 800)

        started = False
        while not stop_event.is_set():
            if self._yield_request.is_set():
                log.info("[BARGE] Ecoute active prioritaire : surveillance rendue.")
                return False
            try:
                chunk = self._q.get(timeout=0.15)
            except queue.Empty:
                continue
            event = det.feed(chunk)
            if event == "start":
                started = True
            elif event == "end":
                started = False          # bruit trop court : on rearme
                det.reset()
            if started and det.current_duration_ms >= trigger_ms:
                if verify is None:
                    return True
                # Verifie l'empreinte sur l'audio accumule jusqu'ici.
                frames = getattr(det, "_frames", None)
                audio = (np.concatenate(frames).astype(np.float32) / 32768.0
                         if frames else np.empty(0, dtype=np.float32))
                if audio.size >= SAMPLE_RATE // 2 and verify(audio):  # >= 0.5 s
                    return True
                started = False          # pas ta voix (ou trop court) : on continue
                det.reset()
        return False

    # ------------------------------------------------------------------
    # BARGE-IN PAR EMPREINTE : fenêtre glissante, Focus puis Timbre
    # ------------------------------------------------------------------
    def surveille_ta_voix(self, stop_event, verificateur, fenetre_s=1.5, pas_s=0.25,
                          part_parole=0.5, seuil_vad=0.5, garde_s=2.5):
        """BARGE-IN : True dès que TA voix est reconnue pendant que Nova parle.

        `verificateur` : core.voiceprint.Verifier (prêt, ok=True). L'audio passe
        dans Focus, réglé sur ton empreinte, qui écrase l'écho de Nova ; toutes les
        `pas_s`, si le VAD voit de la parole sur au moins `part_parole` des
        `fenetre_s` dernières secondes, Timbre vérifie ces secondes-là.

        Fenêtre GLISSANTE et non accumulée depuis le début de la parole, comme
        wait_for_speech : quand Nova parle, cette « parole » commence sur SON
        écho, avant toi. La fenêtre accumulée était surtout de l'écho, rejetée,
        puis tout repartait de zéro pour 1,5 s — ta phrase était souvent finie
        avant. Mesuré sur 6 vraies phrases : 6/6, 3/6, 0/6 selon le niveau d'écho
        en accumulé ; 6/6, 6/6, 5/6 en glissant, sans aucun faux positif.

        Au déclenchement, les `garde_s` dernières secondes de sortie de Focus
        (ta voix, sans l'écho) sont gardées pour record_utterance : sinon le début
        de ta phrase, déjà consommé ici, serait perdu.

        Mêmes règles de verrou que wait_for_speech : un seul lecteur de la file,
        et on rend la main dès qu'une écoute active la demande.
        """
        if not self._read_lock.acquire(timeout=0.5):
            log.info("[BARGE] Micro deja en lecture ailleurs : surveillance ignoree.")
            return False
        try:
            return self._surveille_locked(stop_event, verificateur, fenetre_s, pas_s,
                                          part_parole, seuil_vad, garde_s)
        finally:
            self._read_lock.release()

    def _surveille_locked(self, stop_event, verificateur, fenetre_s, pas_s,
                          part_parole, seuil_vad, garde_s):
        self._drain_queue()
        if getattr(self, "_vad_barge", None) is None:
            self._vad_barge = SileroVAD()      # état séparé du VAD d'écoute
        vad = self._vad_barge
        vad.reset()
        focus = verificateur.nouveau_focus()

        n_fen = int(fenetre_s * SAMPLE_RATE)
        n_pas = int(pas_s * SAMPLE_RATE)
        n_garde = max(n_fen, int(garde_s * SAMPLE_RATE))
        probas = deque(maxlen=max(1, n_fen // FRAME))
        reste = np.empty(0, dtype=np.float32)
        sortie = np.empty(0, dtype=np.float32)      # sortie de Focus, dernières secondes
        vus, prochain = 0, n_fen
        # Bilan, écrit dans le log à chaque fin de surveillance. Sans lui, un
        # barge-in qui ne se déclenche jamais ne laisse AUCUNE trace : c'est ce qui
        # est arrivé au premier essai réel.
        bilan = {"verifs": 0, "parole": 0, "fenetres": 0, "meilleur": float("nan")}
        brut = [] if getattr(self, "_barge_debug_dir", None) else None
        try:
            coupe = self._surveille_boucle(stop_event, verificateur, n_fen, n_pas, n_garde,
                                           part_parole, seuil_vad, vad, focus, probas, reste,
                                           sortie, vus, prochain, bilan, brut)
        finally:
            self._bilan_surveillance(bilan, brut)
        return coupe

    def _bilan_surveillance(self, bilan, brut):
        duree = bilan.get("vus", 0) / SAMPLE_RATE
        if duree < 1.0:
            return                      # surveillance éclair (phrase très courte) : rien à dire
        pct = 100.0 * bilan["parole"] / max(1, bilan["fenetres"])
        log.info(f"[BARGE] surveillance {duree:.1f} s : parole {pct:.0f} %, "
                 f"{bilan['verifs']} verifications, meilleur score {bilan['meilleur']:.2f}"
                 f" -> {'COUPURE' if bilan.get('coupe') else 'pas de coupure'}")
        if brut:
            try:
                import os
                import soundfile as sf
                os.makedirs(self._barge_debug_dir, exist_ok=True)
                chemin = os.path.join(self._barge_debug_dir,
                                      time.strftime("barge_%Y%m%d_%H%M%S.wav"))
                sf.write(chemin, np.concatenate(brut), SAMPLE_RATE)
                log.info(f"[BARGE] audio de la surveillance garde : {chemin}")
            except Exception as e:
                log.info(f"[BARGE] audio de debug non ecrit : {e}")

    def _surveille_boucle(self, stop_event, verificateur, n_fen, n_pas, n_garde, part_parole,
                          seuil_vad, vad, focus, probas, reste, sortie, vus, prochain, bilan, brut):
        verifie = getattr(verificateur, "verify_score", None)
        while not stop_event.is_set():
            if self._yield_request.is_set():
                log.info("[BARGE] Ecoute active prioritaire : surveillance rendue.")
                return False
            try:
                chunk = self._q.get(timeout=0.15)
            except queue.Empty:
                continue
            x = np.asarray(chunk).reshape(-1)
            x = (x.astype(np.float32) / 32768.0) if x.dtype == np.int16 else x.astype(np.float32)

            # Silero exige des fenêtres de 512 ; les blocs de la file n'en font
            # pas toujours 512 une fois rééchantillonnés.
            buf = np.concatenate([reste, x]) if reste.size else x
            n = len(buf) // FRAME
            for i in range(n):
                probas.append(vad.probability(buf[i * FRAME:(i + 1) * FRAME]))
            reste = buf[n * FRAME:].copy()

            if brut is not None and sum(len(b) for b in brut) < 180 * SAMPLE_RATE:
                brut.append(x.copy())
            sortie = np.concatenate([sortie, focus.push(x).audio])[-n_garde:]
            vus += len(x)
            bilan["vus"] = vus
            if vus < prochain:
                continue
            prochain = vus + n_pas
            if len(probas) < probas.maxlen:
                continue
            bilan["fenetres"] += 1
            if float(np.mean(np.asarray(probas) > seuil_vad)) < part_parole:
                continue
            bilan["parole"] += 1
            bilan["verifs"] += 1
            if verifie is not None:
                meme, score = verifie(sortie[-n_fen:], source="focus")
                if not np.isnan(score):
                    bilan["meilleur"] = score if np.isnan(bilan["meilleur"]) else max(bilan["meilleur"], score)
            else:
                meme = verificateur.verify(sortie[-n_fen:], source="focus")
            if meme:
                self._garde_pour_suite(sortie)
                bilan["coupe"] = True
                return True
        return False

    def _garde_pour_suite(self, audio):
        """Garde le début de ta phrase pour le prochain record_utterance."""
        self._suite = (time.monotonic(), np.asarray(audio, dtype=np.float32).copy())

    def _prend_suite(self, max_age_s=60.0):
        """Rend (et oublie) l'audio gardé par un barge-in, s'il est récent.

        60 s : après une coupure, Nova attend encore la fin de la génération du
        LLM avant de réécouter ; la suite de ta phrase s'accumule dans la file
        pendant ce temps et ne doit pas être jetée."""
        suite, self._suite = getattr(self, "_suite", None), None
        if suite is None or time.monotonic() - suite[0] > max_age_s:
            return None
        return suite[1]

    # ------------------------------------------------------------------
    def record_utterance(self, max_seconds: float = 30, on_partial=None) -> "np.ndarray | None":
        """Bloque jusqu'a capter une phrase complete.

        Lit depuis la Queue du flux persistant (aucune reouverture WASAPI).
        La fin de phrase est decidee par le VAD Silero : il laisse passer les
        hesitations courtes et coupe sur un vrai silence.

        on_partial : callback optionnel(audio_f32) appele pendant la phrase (STT
        partiel/streaming) avec l'audio accumule jusque-la, throttle a ~0.8 s.

        Renvoie du numpy float32 16 kHz mono dans [-1, 1], ou None si rien.
        """
        # Un seul lecteur de la Queue a la fois (cf. _read_lock). On demande la
        # priorite pour qu'une surveillance barge-in libere le verrou aussitot.
        self._yield_request.set()
        try:
            with self._read_lock:
                self._yield_request.clear()
                return self._record_utterance_locked(max_seconds, on_partial)
        finally:
            self._yield_request.clear()

    def _record_utterance_locked(self, max_seconds, on_partial):
        # On repart propre : queue videe + detecteur rearme (etat LSTM a zero).
        # SAUF juste après un barge-in : la file contient alors la suite de ta
        # phrase, et le début a été gardé par la surveillance. On réinjecte ce
        # début d'abord, puis on lit la file sans l'avoir vidée.
        suite = self._prend_suite()
        if suite is None:
            self._drain_queue()
        self._detector.reset()

        max_frames = int(max_seconds * SAMPLE_RATE / FRAME)
        got_start = False
        _since_partial = 0

        if suite is not None:
            log.info(f"[BARGE] Reprise de ta phrase : {len(suite) / SAMPLE_RATE:.1f} s gardees.")
            for i in range(0, len(suite), FRAME):
                event = self._detector.feed(suite[i:i + FRAME])
                if event == "start":
                    got_start = True
                elif event == "end":
                    audio_i16 = self._detector.get_utterance()
                    return (audio_i16.astype(np.float32) / 32768.0) if audio_i16.size else None

        for _ in range(max_frames):
            try:
                chunk = self._q.get(timeout=1.0)
            except queue.Empty:
                # Pas de donnee (mute en cours, ou stream silencieux) : on continue
                # sauf si une phrase etait deja commencee (evite de rester bloque).
                if got_start:
                    break
                continue

            event = self._detector.feed(chunk)
            if event == "start":
                got_start = True
            elif event == "end":
                audio_i16 = self._detector.get_utterance()
                if audio_i16.size == 0:
                    return None
                return (audio_i16.astype(np.float32) / 32768.0)

            # STT partiel : envoie l'audio en cours ~toutes les 0.8 s de parole.
            if on_partial is not None and got_start:
                _since_partial += 1
                if _since_partial >= 25:   # ~25 fenetres de 32 ms
                    _since_partial = 0
                    frames = getattr(self._detector, "_frames", None)
                    if frames:
                        try:
                            on_partial(np.concatenate(frames).astype(np.float32) / 32768.0)
                        except Exception:
                            pass

        # Timeout / max atteint : on rend ce qu'on a si une phrase etait en cours.
        if got_start and self._detector.is_speaking:
            audio_i16 = self._detector.get_utterance()
            if audio_i16.size:
                return (audio_i16.astype(np.float32) / 32768.0)
        return None