"""
Banc d'essai Alkove : wake word (Spot) et barge-in (Focus + Timbre), contre ce
que Nova fait AUJOURD'HUI.

Alkove n'est pas du TTS : c'est un SDK voix d'ENTREE, local, Apache-2.0
(https://github.com/alkove-ai/alkove). Ce banc répond à deux questions :

  --wake    Spot, avec le mot « nova », détecte-t-il mieux et plus légèrement que
            la veille actuelle (Whisper small -> WakeDetector Levenshtein) ?
  --barge   Focus + une empreinte Timbre rendent-ils le barge-in utilisable sur
            haut-parleurs, là où le VAD seul coupe Nova sur sa propre voix ?
  --live    même test que --barge avec TON micro et TES haut-parleurs (la
            simulation ne remplace pas l'acoustique réelle de ta pièce).
  --enregistre
            enregistre TA voix (14 prises « Nova », 10 phrases sans le mot, 20 s
            de silence, ~5 min), puis évalue : veille actuelle, Spot, et Spot
            calibré sur tes 3 premières prises. C'est le seul test du wake word
            qui compte vraiment. --reel ré-évalue sans réenregistrer.

    python essai_alkove.py --wake --barge
    python essai_alkove.py --alkove-dir C:\\chemin\\vers\\alkove_pkg --wake

Alkove est une dépendance de Nova (requirements.txt, barge-in) : ce banc
l'importe depuis le venv, ou depuis --alkove-dir. Nova embarque seulement Focus,
Cue et Timbre (models/alkove/) ; le banc a aussi besoin de Spot et Lex, qu'il
télécharge une fois (~7 Mo en tout, sha256 vérifiés) dans --alkove-cache ou le
cache par défaut d'Alkove.

LIMITES, à lire avant de conclure quoi que ce soit :

  - Le corpus de wake word est SYNTHÉTIQUE (Kokoro, Windows SAPI) : aucune de ces
    voix n'est la tienne. Un faux négatif ici ne dit pas que Spot te raterait.
    Le seul vrai test passe par ta voix réelle et ton micro.
  - Le barge-in utilise UN seul extrait réel de ta voix (ma_voix.wav, 5,7 s,
    moitié pour l'enrôlement, moitié pour le test). L'écho de Nova est SIMULÉ
    (réponse de pièce synthétique), pas enregistré.
  - Le détecteur « actuel » est le VRAI code de core/listener.py
    (Listener.wait_for_speech), pas une copie.
"""

import argparse
import os
import queue
import sys
import threading
import time

import numpy as np

RACINE = os.path.dirname(os.path.abspath(__file__))
SORTIE = os.path.join(RACINE, "essais_alkove")
sys.path.insert(0, RACINE)

SR = 16000
CHUNK = 512            # 32 ms : la taille de bloc réelle de core/listener.py (FRAME)


# ---------------------------------------------------------------------------
# Alkove
# ---------------------------------------------------------------------------
def charge_alkove(dossier_pkg, cache):
    """Importe alkove (venv ou --alkove-dir) et charge ses cinq modèles."""
    if dossier_pkg:
        sys.path.insert(0, dossier_pkg)
    import alkove
    modeles = alkove.Models.load(["focus", "cue", "spot", "lex", "timbre"], cache=cache)
    return alkove, modeles


# ---------------------------------------------------------------------------
# Audio : synthèse, bruit, écho
# ---------------------------------------------------------------------------
def vers_16k(x, sr):
    import librosa
    x = np.asarray(x, dtype=np.float32)
    return x if sr == SR else librosa.resample(x, orig_sr=sr, target_sr=SR).astype(np.float32)


def kokoro(texte, voix, lang, vitesse=1.0):
    """Synthèse via la session Kokoro partagée du banc de voix."""
    import essai_voix
    s, sr = essai_voix._kokoro_session().create(texte, voice=voix, speed=vitesse, lang=lang)
    return vers_16k(s, sr)


def sapi(texte, nom="Hortense"):
    import essai_voix
    os.makedirs(essai_voix.SORTIE, exist_ok=True)
    s, sr = essai_voix._sapi(nom)()(texte)
    return vers_16k(s, sr)


def rms(x):
    """RMS sur les échantillons ACTIFS seulement : le silence ne doit pas tirer
    le niveau d'une voix vers le bas."""
    x = np.asarray(x, dtype=np.float64)
    actif = x[np.abs(x) > 0.02 * (np.abs(x).max() + 1e-12)]
    return float(np.sqrt(np.mean(actif ** 2))) if actif.size else 0.0


def bruit_rose(n, rng, niveau):
    """Bruit de pièce : spectre en 1/f, au niveau RMS demandé."""
    b = rng.standard_normal(n)
    f = np.fft.rfft(b)
    f /= np.sqrt(np.maximum(np.arange(len(f)), 1))
    p = np.fft.irfft(f, n)
    return (p / (np.sqrt(np.mean(p ** 2)) + 1e-12) * niveau).astype(np.float32)


def echo_de_piece(nova, rng, rt60=0.35):
    """Ce que le micro capte de la voix de Nova sortant des haut-parleurs :
    chemin direct à 20 ms, queue de réverbération exponentielle, bande passante
    de petits haut-parleurs. Synthétique : l'acoustique de ta pièce sera autre."""
    from scipy import signal as sg
    n = int(SR * 0.5)
    t = np.arange(n) / SR
    ir = rng.standard_normal(n) * np.exp(-6.9 * t / rt60) * 0.25
    ir[int(0.02 * SR)] += 1.0
    e = sg.fftconvolve(nova, ir)[:len(nova)]
    sos = sg.butter(2, [200 / (SR / 2), 6000 / (SR / 2)], btype="band", output="sos")
    return sg.sosfilt(sos, e).astype(np.float32)


def rogne(x, marge_ms=50):
    """Retire le silence avant et après la voix. Sans ça, la latence mesurée en
    barge-in compterait la demi-seconde de silence du début d'une prise."""
    fen = int(0.02 * SR)
    n = len(x) // fen
    if n == 0:
        return x
    e = np.sqrt(np.mean(x[:n * fen].reshape(n, fen) ** 2, axis=1))
    actifs = np.nonzero(e > 0.1 * e.max())[0]
    if not actifs.size:
        return x
    m = int(marge_ms / 1000 * SR)
    return x[max(0, actifs[0] * fen - m):min(len(x), (actifs[-1] + 1) * fen + m)]


def voix_user():
    """(enrôlement, [extraits de test], source) de la voix de l'utilisateur.

    Priorité aux enregistrements de --enregistre : ~50 s de ta voix, sur ton
    micro ACTUEL. Les 4 premières phrases enrôlent, les autres servent de test —
    jamais les mêmes, sinon le détecteur reconnaîtrait un audio déjà vu.
    Repli : ma_voix.wav (5,7 s, enregistré sur un ancien micro), coupé en deux.
    """
    import json
    import soundfile as sf
    chemin = os.path.join(VOIX_DIR, "manifest.json")
    if os.path.exists(chemin):
        manifest = json.load(open(chemin, encoding="utf-8"))
        phrases = []
        for m in manifest:
            if m["kind"] != "neg":
                continue
            x, sr = sf.read(os.path.join(VOIX_DIR, m["file"]), dtype="float32")
            phrases.append(rogne(vers_16k(x if x.ndim == 1 else x[:, 0], sr)))
        if len(phrases) >= 6:
            pause = np.zeros(int(0.2 * SR), dtype=np.float32)
            enrol = np.concatenate([np.concatenate([p, pause]) for p in phrases[:4]])
            return enrol, phrases[4:], f"tes enregistrements ({os.path.basename(VOIX_DIR)}/)"

    x, sr = sf.read(os.path.join(RACINE, "ma_voix.wav"), dtype="float32")
    x = vers_16k(x if x.ndim == 1 else x[:, 0], sr)
    fen = int(0.1 * SR)
    lo, hi = int(2.2 * SR), int(3.8 * SR)
    energies = [(np.sqrt(np.mean(x[i:i + fen] ** 2)), i) for i in range(lo, hi, fen // 2)]
    _, cut = min(energies)
    return x[:cut], [x[cut:]], "ma_voix.wav (ancien micro)"


def decoupe_voix_user():
    """Compatibilité : (enrôlement, premier extrait de test)."""
    enrol, tests, _ = voix_user()
    return enrol, tests[0]


# ---------------------------------------------------------------------------
# WAKE WORD : Spot contre la veille actuelle
# ---------------------------------------------------------------------------
POSITIFS = ["Nova.", "Hey Nova.", "Salut Nova.", "Ok Nova, ouvre le bloc-notes.",
            "Nova, quelle heure est-il ?"]

# Les « presque » comptent plus que le reste : c'est là qu'un détecteur par
# transcription ET un détecteur acoustique se trompent différemment.
NEGATIFS_FR = [
    "Il faut que je rende ce devoir avant vendredi.",
    "Ça ne va pas du tout, j'ai raté mon examen.",            # « ça ne va » ~ « no va »
    "Ça nous va très bien, on prend celle-là.",                # « nous va »
    "C'est une grande innovation dans le domaine.",            # « innova- »
    "La supernova est l'explosion d'une étoile massive.",      # contient « nova »
    "Il n'y a pas de nouveau message dans ta boîte.",
    "On se retrouve en novembre pour la remise des diplômes.",
    "Casanova est un personnage de roman.",
    "Je vais à la bibliothèque après le cours de probabilités.",
    "Peux-tu baisser un peu la musique, s'il te plaît ?",
    "Ouvre le dossier de travaux dirigés numéro trois.",
    "Le professeur a rendu les copies hier soir.",
    "Quel temps fera-t-il demain à Rennes ?",
    "Mon frère vient manger ce week-end avec sa copine.",
    "J'ai oublié mon chargeur chez mes parents.",
    "On a une réunion à quatorze heures, n'oublie pas.",
    "Ce n'est pas ce que je voulais dire, tu m'as mal compris.",
    "La nouvelle version du logiciel est enfin disponible.",
    "Il y a trop de bruit dans cette pièce, je n'entends rien.",
    "Tu veux un café ou plutôt un thé ?",
    "Le train de neuf heures est annulé à cause de la neige.",
    "Je n'ai jamais vu un match aussi ennuyeux.",
    "Elle a trouvé un nouveau travail dans une start-up.",
    "Passe-moi le sel, s'il te plaît.",
    "On devrait prendre une pause, j'ai mal à la tête.",
]
NEGATIFS_EN = [
    "I found four unread emails since yesterday.",
    "Opened the file for you.",
    "Brightness set to forty five percent.",
    "The nova is a star that suddenly becomes brighter.",
    "Do you want me to close it?",
    "Sorry, I can't reach the model.",
]


def corpus_wake(rng):
    """Retourne {groupe: [(libellé, audio16k)]}."""
    c = {"pos_fr_kokoro": [], "pos_fr_sapi": [], "pos_en_kokoro": [],
         "neg_fr": [], "neg_en": []}
    for t in POSITIFS:
        for v in (0.9, 1.0, 1.15):
            c["pos_fr_kokoro"].append((f"{t} x{v}", kokoro(t, "ff_siwis", "fr-fr", v)))
        c["pos_fr_sapi"].append((t, sapi(t, "Hortense")))
    for t in ("Nova.", "Hey Nova.", "Ok Nova, what time is it?"):
        c["pos_en_kokoro"].append((t, kokoro(t, "af_heart", "en-us")))
    for i, t in enumerate(NEGATIFS_FR):
        c["neg_fr"].append((t, kokoro(t, "ff_siwis", "fr-fr") if i % 2 == 0 else sapi(t, "Hortense")))
    for t in NEGATIFS_EN:
        c["neg_en"].append((t, kokoro(t, "af_heart", "en-us")))
    return c


def avec_marges(a, rng, niveau=0.002):
    """Une seconde de bruit avant et après : un énoncé réel n'est jamais collé
    aux bords, et Spot a besoin de sa pause de fin pour conclure."""
    n = SR
    return np.concatenate([bruit_rose(n, rng, niveau), a, bruit_rose(n, rng, niveau)])


def spot_detecte(alkove, modeles, mot, audio, contexte):
    """(détecté, score max, durée de calcul en s) pour un extrait."""
    ecoute = alkove.Listener(modeles, [mot], context=contexte)
    # -inf et pas 0 : les scores de Spot sont des logits (seuil « anywhere » = -1,26).
    # Initialiser a 0 ecrasait tout score negatif et affichait « 0.00 » partout.
    meilleur, vu = float("-inf"), False
    t0 = time.perf_counter()
    for i in range(0, len(audio), CHUNK):
        for h in ecoute.push(audio[i:i + CHUNK]):
            for _, s in h.scores:
                meilleur = max(meilleur, s)
            if h.wakes:
                vu = True
    return vu, meilleur, time.perf_counter() - t0


def charge_whisper_veille():
    """Whisper `small`, exactement comme la veille de Nova (beam 1, sans prompt),
    SANS charger large-v3 : la VRAM est presque pleine (Ollama + qwen3 résidents)."""
    from core.nvidia_dll import add_nvidia_dll_dirs
    add_nvidia_dll_dirs()
    from faster_whisper import WhisperModel
    for dev, ct in (("cuda", "float16"), ("cuda", "int8_float16"), ("cpu", "int8")):
        try:
            m = WhisperModel("small", device=dev, compute_type=ct)
            return m, f"{dev}/{ct}"
        except Exception as e:
            print(f"    whisper small {dev}/{ct} indisponible ({str(e)[:60]})")
    raise RuntimeError("whisper small introuvable")


def veille_actuelle(whisper, detecteur, audio):
    """(détecté, texte, durée) : le chemin réel de _handle_wake_turn."""
    t0 = time.perf_counter()
    segs, _ = whisper.transcribe(audio, language="fr", beam_size=1, vad_filter=False)
    texte = " ".join(s.text.strip() for s in segs).strip().lower()
    return detecteur.detect(texte), texte, time.perf_counter() - t0


def test_wake(alkove, modeles, rng):
    import yaml
    from core.wake import WakeDetector
    cfg = yaml.safe_load(open(os.path.join(RACINE, "config.yaml"), encoding="utf-8"))
    wk = cfg.get("wake", {})
    detecteur = WakeDetector(cfg.get("name", "Nova"), wk.get("triggers"), wk.get("variants"))

    print("\n== WAKE WORD ==")
    print("  corpus synthétique en cours...")
    corpus = corpus_wake(rng)
    corpus = {g: [(l, avec_marges(a, rng)) for l, a in items] for g, items in corpus.items()}

    lex = alkove.Lex(modeles)
    mot = lex.compile("Nova", "fr")
    print(f"  Spot : mot {mot.text!r}, calibré={mot.calibrated}, seuils={mot.thresholds}")
    for w in mot.warnings:
        print(f"    avertissement : {w}")

    whisper, dispositif = charge_whisper_veille()
    veille_actuelle(whisper, detecteur, corpus["pos_fr_kokoro"][0][1])      # chauffe
    print(f"  Whisper small sur {dispositif}")

    lignes, details = [], []
    configs = [("Whisper small + WakeDetector (actuel)", "w"),
               ("Spot, contexte « anywhere »", "anywhere"),
               ("Spot, contexte « pause »", "pause")]
    stats = {}
    scores_spot = {}
    for nom, mode in configs:
        stats[nom] = {"t": 0.0, "audio": 0.0, "groupes": {}}
        for groupe, items in corpus.items():
            ok, rates = 0, []
            for libelle, audio in items:
                if mode == "w":
                    vu, texte, dt = veille_actuelle(whisper, detecteur, audio)
                    info = texte
                else:
                    vu, score, dt = spot_detecte(alkove, modeles, mot, audio, mode)
                    info = f"score max {score:.2f}"
                    scores_spot.setdefault((mode, groupe), []).append(score)
                stats[nom]["t"] += dt
                stats[nom]["audio"] += len(audio) / SR
                if vu:
                    ok += 1
                attendu = groupe.startswith("pos")
                if vu != attendu:
                    rates.append(f"{libelle!r} -> {info[:60]}")
            stats[nom]["groupes"][groupe] = (ok, len(items))
            details.extend((nom, groupe, r) for r in rates)

    # Bruit seul : 3 minutes de pièce, Spot tourne EN CONTINU (Whisper ne tourne
    # que sur les énoncés que le VAD isole, donc pas sur du bruit pur).
    bruit = bruit_rose(SR * 180, rng, 0.004)
    ecoute = alkove.Listener(modeles, [mot], context="anywhere")
    c0, t0 = time.process_time(), time.perf_counter()
    fausses = 0
    for i in range(0, len(bruit), CHUNK):
        for h in ecoute.push(bruit[i:i + CHUNK]):
            fausses += len(h.wakes)
    cpu = time.process_time() - c0
    mur = time.perf_counter() - t0

    print("\n  Détections (ok/total). pos_* : plus haut = mieux. neg_* : plus bas = mieux.")
    groupes = list(corpus)
    print(f"  {'configuration':40}" + "".join(f"{g:>16}" for g in groupes) + f"{'RTF':>8}")
    for nom, _ in configs:
        s = stats[nom]
        rtf = s["t"] / max(s["audio"], 1e-9)
        cases = "".join(f"{s['groupes'][g][0]:>10}/{s['groupes'][g][1]:<5}" for g in groupes)
        print(f"  {nom:40}{cases}{rtf:8.3f}")
    print("\n  Scores de Spot (logits ; il declenche au-dessus du seuil du contexte) :")
    for mode in ("anywhere", "pause"):
        seuil = mot.thresholds.get(mode)
        print(f"    contexte {mode}, seuil {seuil:.2f}")
        for g in groupes:
            sc = scores_spot.get((mode, g), [])
            if sc:
                print(f"      {g:14} min {min(sc):6.2f}  mediane {np.median(sc):6.2f}  max {max(sc):6.2f}")
    print(f"\n  Spot sur 180 s de bruit de pièce : {fausses} déclenchement(s), "
          f"{cpu / 180 * 100:.1f} % d'un coeur ({cpu:.1f} s de CPU)")
    print("\n  Erreurs détaillées :")
    for nom, groupe, r in details[:30]:
        print(f"    [{nom[:22]:22}] {groupe:14} {r}")
    if len(details) > 30:
        print(f"    ... {len(details) - 30} autres")
    return stats, fausses, cpu, details


# ---------------------------------------------------------------------------
# BARGE-IN
# ---------------------------------------------------------------------------
class FileTemps(queue.Queue):
    """Queue de blocs audio qui compte les blocs servis : donne l'instant de
    détection sans toucher à listener.py."""

    def __init__(self, blocs):
        super().__init__()
        self.n = 0
        for b in blocs:
            self.put(b)

    def get(self, block=True, timeout=None):
        v = super().get(block, timeout)
        self.n += 1
        return v


class FinDeFlux:
    """stop_event qui se lève quand tout l'audio a été servi."""

    def __init__(self, q):
        self.q = q

    def is_set(self):
        return self.q.empty()


def barge_actuel(audio, verifie=None, seuil=0.85, min_ms=400):
    """Le VRAI Listener.wait_for_speech de Nova. Renvoie l'instant (s) ou None."""
    from core.listener import Listener
    lst = Listener.__new__(Listener)
    blocs = [audio[i:i + CHUNK].astype(np.float32) for i in range(0, len(audio) - CHUNK + 1, CHUNK)]
    lst._q = FileTemps(blocs)
    lst._read_lock = threading.Lock()
    lst._yield_request = threading.Event()
    lst._drain_queue = lambda: None      # il vide la file au départ : ici elle EST le signal
    ok = lst.wait_for_speech(FinDeFlux(lst._q), threshold=seuil, min_speech_ms=min_ms, verify=verifie)
    return lst._q.n * CHUNK / SR if ok else None


def barge_alkove(alkove, modeles, audio, empreinte=None, near=False):
    """Chain d'Alkove : Focus (voix la plus proche, ou celle de l'empreinte) puis
    Cue. Renvoie l'instant (s) du premier « speechstart », ou None."""
    chaine = alkove.Chain(modeles, gate=False, normalize=False, sleep=False,
                          voiceprint=empreinte, near=near,
                          speech=alkove.SpeechParams(start_secs=0.4))
    hop = alkove.Chain.HOP
    for i in range(0, len(audio) - hop + 1, hop):
        _, evts = chaine.step(audio[i:i + hop])
        for e in evts:
            if e["type"] == "speechstart":
                return (i + hop) / SR
    return None


def scenarios(rng, nova, users):
    """Génère (nom, audio, début_user | None). Niveaux d'écho relatifs à la voix
    de l'utilisateur : 0,5 = Nova plus faible que toi au micro, 2 = deux fois plus fort
    (haut-parleurs d'ordinateur portable collés au micro). Chaque extrait de ta
    voix passe une fois par niveau : plus d'extraits = moins de hasard."""
    ru = float(np.mean([rms(u) for u in users]))
    n = SR * 10
    nova = np.concatenate([nova, np.zeros(max(0, n - len(nova)), dtype=np.float32)])[:n]
    sorties = []

    for k in range(3):
        sorties.append(("S0 pièce seule", bruit_rose(n, rng, 0.003), None))
    for niveau in (0.5, 1.0, 2.0):
        for k in range(3):
            e = echo_de_piece(nova, rng)
            e *= niveau * ru / (rms(e) + 1e-12)
            sorties.append((f"S1 écho seul x{niveau}", e + bruit_rose(n, rng, 0.003), None))
    for niveau in (0.5, 1.0, 2.0):
        for user in users:
            e = echo_de_piece(nova, rng)
            e *= niveau * ru / (rms(e) + 1e-12)
            m = e + bruit_rose(n, rng, 0.003)
            d = int(3.0 * SR)
            u = user[:n - d]
            m[d:d + len(u)] += u
            sorties.append((f"S2 toi sur Nova x{niveau}", m, 3.0))
    for user in users:
        m = bruit_rose(n, rng, 0.003)
        d = int(1.0 * SR)
        u = user[:n - d]
        m[d:d + len(u)] += u
        sorties.append(("S3 toi seul", m, 1.0))
    return sorties


def barge_glissant(audio, verifie, fenetre_s=1.5, pas_s=0.25, part_parole=0.5, seuil_vad=0.5):
    """PROTOTYPE, pas le code de Nova : vérifie en continu les `fenetre_s`
    DERNIÈRES secondes, tous les `pas_s`, tant qu'il y a de la parole.

    Pourquoi : wait_for_speech accumule depuis le début de la parole détectée.
    Quand Nova parle, cette « parole » commence sur SON écho, avant toi : la
    fenêtre vérifiée est surtout de l'écho, rejetée, puis tout repart de zéro
    pour 1,5 s de plus — ta phrase courte est souvent finie avant. Une fenêtre
    glissante s'aligne sur ta voix dès qu'elle domine les 1,5 dernières secondes."""
    from core.vad import SileroVAD, WINDOW_SAMPLES
    vad = SileroVAD()
    n_fen = int(fenetre_s * SR)
    n_pas = int(pas_s * SR)
    probas = []
    prochain = n_fen
    for i in range(0, len(audio) - WINDOW_SAMPLES + 1, WINDOW_SAMPLES):
        bloc = (np.clip(audio[i:i + WINDOW_SAMPLES], -1, 1) * 32767).astype(np.int16)
        probas.append(vad.probability(bloc))
        fin = i + WINDOW_SAMPLES
        if fin < prochain:
            continue
        prochain = fin + n_pas
        derniers = probas[-(n_fen // WINDOW_SAMPLES):]
        if np.mean(np.asarray(derniers) > seuil_vad) < part_parole:
            continue
        if verifie(audio[fin - n_fen:fin]):
            return fin / SR
    return None


def focus_timbre_pour(alkove, modeles, timbre, empreinte):
    """Focus garde ta voix (empreinte) et retire l'écho de Nova, PUIS Timbre
    vérifie sur cette sortie nettoyée. Le meilleur candidat en simulation quand
    l'écho est fort. Coûteux tel quel (Focus repasse sur chaque fenêtre) : dans
    Nova, Focus tournerait en flux continu, une seule fois par échantillon."""
    def verifie(a):
        sortie = alkove.process(modeles, a, focus=True, voiceprint=empreinte, cue=False).audio
        if len(sortie) < int(1.5 * SR):
            return False
        return alkove.Timbre.verify(empreinte, timbre.embed(sortie, source="focus"),
                                    level="strict")[0]
    return verifie


def timbre_strict_pour(alkove, timbre, empreinte):
    """Vérification Timbre pour wait_for_speech. `strict` et PAS `balanced` : le
    seuil de `balanced` s'adapte à la quantité de voix et devient laxiste sur un
    extrait court — à 1,5 s il acceptait une voix étrangère à 0,30."""
    def verifie(a):
        if len(a) < int(1.5 * SR):
            return False
        return alkove.Timbre.verify(empreinte, timbre.embed(a), level="strict")[0]
    return verifie


def test_barge(alkove, modeles, rng):

    print("\n== BARGE-IN ==")
    enrol, users, source = voix_user()
    ru = float(np.mean([rms(u) for u in users]))
    print(f"  ta voix, depuis {source} : {len(enrol) / SR:.1f} s pour l'enrôlement, "
          f"{len(users)} extrait(s) de test ({sum(len(u) for u in users) / SR:.1f} s)")

    nova = kokoro("I found four unread emails since yesterday: two ads, an electricity bill, "
                  "and a message from your brother asking if you're free on Saturday afternoon.",
                  "af_heart", "en-us")
    autre = np.concatenate([kokoro("Il faut que je rende ce devoir avant vendredi, tu peux m'aider ?",
                                   "ff_siwis", "fr-fr"), sapi("Passe-moi le sel s'il te plaît.")])

    # Empreintes, enrôlées sur les extraits d'enrôlement SEULEMENT.
    timbre = alkove.Timbre(modeles)
    print_alkove = timbre.embed(enrol)

    timbre_strict = timbre_strict_pour(alkove, timbre, print_alkove)

    focus_puis_timbre = focus_timbre_pour(alkove, modeles, timbre, print_alkove)

    detecteurs = [
        ("Nova actuel : VAD seul",             lambda a: barge_actuel(a)),
        ("Alkove Focus + Cue (événement)",     lambda a: barge_alkove(alkove, modeles, a, print_alkove)),
        # Le VAD de Nova déclenche, Timbre tranche : à 1,5 s, la durée minimale de Timbre.
        ("Nova VAD + Timbre strict, 1,5 s",    lambda a: barge_actuel(a, timbre_strict, min_ms=1500)),
        ("Nova VAD + Focus > Timbre, 1,5 s",   lambda a: barge_actuel(a, focus_puis_timbre, min_ms=1500)),
        # Prototypes : fenêtre GLISSANTE au lieu d'accumuler depuis le début.
        ("PROTO glissant + Timbre strict",     lambda a: barge_glissant(a, timbre_strict)),
        ("PROTO glissant + Focus > Timbre",    lambda a: barge_glissant(a, focus_puis_timbre)),
    ]

    sc = scenarios(rng, nova, users)
    # S4 : quelqu'un d'AUTRE parle (télé, collègue) pendant que Nova se tait.
    for k in range(2):
        m = bruit_rose(SR * 10, rng, 0.003)
        d = int(1.0 * SR)
        a = autre * (ru / (rms(autre) + 1e-12))
        m[d:d + len(a)] += a[:SR * 10 - d]
        sc.append(("S4 autre voix, Nova muette", m, None))

    resultats = {}
    for nom, f in detecteurs:
        t0 = time.perf_counter()
        par_sc = {}
        for etiquette, audio, debut in sc:
            t = f(audio)
            if debut is None:
                issue = "FAUX POSITIF" if t is not None else "ok"
                lat = None
            elif t is None:
                issue, lat = "manque", None
            elif t < debut:
                issue, lat = "FAUX POSITIF", None          # a coupé AVANT que tu parles
            else:
                issue, lat = "touche", t - debut
            par_sc.setdefault(etiquette, []).append((issue, lat))
        resultats[nom] = (par_sc, time.perf_counter() - t0)

    print("\n  Par scénario : nombre de runs « ok / touche » sur le total ; FP = coupé à tort.")
    etiquettes = list(dict.fromkeys(e for e, _, _ in sc))
    for nom, (par_sc, dt) in resultats.items():
        print(f"\n  {nom}   ({dt:.1f} s pour {len(sc)} runs)")
        for e in etiquettes:
            runs = par_sc[e]
            fp = sum(1 for i, _ in runs if i == "FAUX POSITIF")
            bons = sum(1 for i, _ in runs if i in ("ok", "touche"))
            lats = [l for _, l in runs if l is not None]
            suppl = f"   latence médiane {np.median(lats) * 1000:.0f} ms" if lats else ""
            manque = sum(1 for i, _ in runs if i == "manque")
            print(f"    {e:28} {bons}/{len(runs)} bon   FP {fp}   manqués {manque}{suppl}")
    return resultats


# ---------------------------------------------------------------------------
# LIVE : TON micro, TES haut-parleurs (non exécuté par l'auteur du banc)
# ---------------------------------------------------------------------------
def joue_et_enregistre(audio16k, micro, marge_s=1.0):
    """Joue `audio16k` sur la sortie par défaut ET enregistre `micro` en même temps.

    Deux flux SÉPARÉS, chacun à sa fréquence native : le micro BIRO UM1 tourne à
    32 kHz, des haut-parleurs souvent à 48 kHz. sd.playrec impose une seule
    fréquence aux deux et échoue sous WASAPI dès qu'elles diffèrent."""
    import librosa
    import sounddevice as sd
    info_in = sd.query_devices(micro, "input")
    sr_in = int(info_in["default_samplerate"])
    sr_out = int(sd.query_devices(kind="output")["default_samplerate"])
    sortie = librosa.resample(audio16k, orig_sr=SR, target_sr=sr_out).astype(np.float32)
    blocs = []
    with sd.InputStream(device=micro, samplerate=sr_in, dtype="float32",
                        channels=min(int(info_in["max_input_channels"]), 2),
                        callback=lambda d, f, t, s: blocs.append(d.copy())):
        sd.play(sortie, sr_out)
        sd.wait()
        sd.sleep(int(marge_s * 1000))
    rec = np.concatenate(blocs).mean(axis=1)
    return vers_16k(rec, sr_in)


def test_live(alkove, modeles, repetitions=2):
    """Nova (simulée) parle sur tes haut-parleurs pendant que ton micro enregistre.
    Passe « silence » : tu te tais -> mesure l'auto-coupure. Passe « parole » : tu
    parles par-dessus dès 3 s -> mesure si Nova te laisse la couper.

    Les enregistrements sont gardés dans essais_alkove/live/ : on pourra rejouer
    les futurs détecteurs dessus sans te refaire parler.
    Ferme Nova avant. NON TESTÉ par l'auteur : joue du son et ouvre ton micro."""
    import soundfile as sf
    import sounddevice as sd

    print("\n== LIVE ==")
    micro = micro_choisi()
    print(f"  micro : [{micro}] {sd.query_devices(micro, 'input')['name']}")
    print(f"  sortie : {sd.query_devices(kind='output')['name']}")
    print("  Ferme Nova. Mets le volume à ton niveau d'usage habituel, sur HAUT-PARLEURS.")
    nova = kokoro("I found four unread emails since yesterday: two ads, an electricity bill, "
                  "and a message from your brother asking if you're free on Saturday afternoon.",
                  "af_heart", "en-us")
    enrol, _, source = voix_user()
    print(f"  empreinte Timbre enrôlée depuis {source}")
    timbre = alkove.Timbre(modeles)
    empreinte = timbre.embed(enrol)
    timbre_strict = timbre_strict_pour(alkove, timbre, empreinte)
    focus_timbre = focus_timbre_pour(alkove, modeles, timbre, empreinte)
    detecteurs = [("Nova actuel : VAD seul", lambda a: barge_actuel(a)),
                  ("Nova VAD + Timbre strict, 1,5 s", lambda a: barge_actuel(a, timbre_strict, min_ms=1500)),
                  ("Alkove Focus + Cue (empreinte)", lambda a: barge_alkove(alkove, modeles, a, empreinte)),
                  # Le candidat retenu en simulation : c'est lui que ce test doit confirmer.
                  ("CANDIDAT glissant + Focus > Timbre", lambda a: barge_glissant(a, focus_timbre))]

    dossier = os.path.join(SORTIE, "live")
    os.makedirs(dossier, exist_ok=True)
    for passe, consigne in (("silence", "TAIS-TOI pendant que Nova parle."),
                            ("parole", "Attends ~3 s, puis PARLE par-dessus Nova (une phrase normale).")):
        for r in range(repetitions):
            input(f"\n  Passe « {passe} » {r + 1}/{repetitions} : {consigne}  [Entrée pour lancer] ")
            audio = joue_et_enregistre(nova, micro)
            sf.write(os.path.join(dossier, f"{passe}_{r}.wav"), audio, SR)
            print(f"  enregistré {len(audio) / SR:.1f} s, niveau {rms(audio):.4f}")
            for nom, f in detecteurs:
                t = f(audio)
                if passe == "silence":
                    verdict = "FAUX POSITIF (se coupe seule)" if t is not None else "ok"
                else:
                    verdict = ("MANQUÉ" if t is None else
                               f"coupée à {t:.1f} s" + (" — AVANT que tu parles : FAUX POSITIF" if t < 2.8 else ""))
                print(f"    {nom:38} {verdict}")


# ---------------------------------------------------------------------------
# WAKE WORD SUR TA VRAIE VOIX : enregistrement guidé, puis mêmes détecteurs
# ---------------------------------------------------------------------------
VOIX_DIR = os.path.join(SORTIE, "voix")

# (texte à dire, distance). Les 3 premières prises « Nova. » servent à CALIBRER
# Spot sur ta voix (Enroller) et sont EXCLUES de l'évaluation : tester un
# détecteur sur l'audio qui l'a réglé ne mesurerait rien.
PROTOCOLE_POS = [
    ("Nova.", "normal"), ("Nova.", "normal"), ("Nova.", "normal"),
    ("Hey Nova.", "normal"), ("Hey Nova.", "normal"), ("Salut Nova.", "normal"),
    ("Ok Nova, quelle heure est-il ?", "normal"), ("Nova, ouvre le bloc-notes.", "normal"),
    ("Nova.", "loin"), ("Nova.", "loin"), ("Hey Nova.", "loin"), ("Hey Nova.", "loin"),
    ("Ok Nova, ouvre le bloc-notes.", "loin"), ("Nova, quelle heure est-il ?", "loin"),
]
N_ENROL = 3

# Des phrases SANS le mot, dont les presque-homophones : c'est là que ta propre
# voix peut tromper Spot, ou Whisper.
PROTOCOLE_NEG = [
    "Ça ne va pas du tout, j'ai raté mon examen.",
    "Ça nous va très bien, on prend celle-là.",
    "C'est une grande innovation dans le domaine.",
    "La supernova est l'explosion d'une étoile massive.",
    "Casanova est un personnage de roman.",
    "Il n'y a pas de nouveau message dans ta boîte.",
    "On se retrouve en novembre pour la remise des diplômes.",
    "Peux-tu baisser un peu la musique, s'il te plaît ?",
    "Quel temps fera-t-il demain à Rennes ?",
    "Passe-moi le sel, s'il te plaît.",
]
SEC_POS, SEC_NEG, SEC_BRUIT = 3.5, 5.0, 20.0


MICRO = None       # renseigné par --micro ; None = le micro choisi par config.yaml


def resous_micro(motif):
    """Index d'un micro d'ENTRÉE à partir d'un morceau de nom (« biro ») ou d'un
    index. WASAPI de préférence, comme Nova : c'est l'API la plus stable.

    Existe parce que config.yaml (mic.name) pointe sur UN micro précis : changer
    de micro sans toucher à la config enregistrerait sur l'ancien."""
    import sounddevice as sd
    if str(motif).isdigit():
        return int(motif)
    apis = sd.query_hostapis()
    trouves = [(i, d) for i, d in enumerate(sd.query_devices())
               if d["max_input_channels"] > 0 and str(motif).lower() in d["name"].lower()]
    if not trouves:
        raise RuntimeError(f"aucun micro d'entrée ne contient « {motif} » : lance lister_micros.py")
    trouves.sort(key=lambda t: "WASAPI" not in apis[t[1]["hostapi"]]["name"])
    return trouves[0][0]


def micro_choisi():
    """Index du micro : --micro s'il est donné, sinon celui que Nova choisit
    d'après config.yaml (mic.name). None = micro par défaut de Windows."""
    import yaml
    from core.listener import Listener
    if MICRO:
        return resous_micro(MICRO)
    cfg = yaml.safe_load(open(os.path.join(RACINE, "config.yaml"), encoding="utf-8"))
    return Listener.__new__(Listener)._resolve_device(cfg.get("mic", {}))


def enregistre_micro(secondes):
    """Enregistre sur le MÊME micro que Nova (core.listener choisit par nom et
    préfère WASAPI), à sa fréquence native, puis ramène à 16 kHz mono.

    NON TESTÉ par l'auteur : ouvre ton micro. Ferme Nova avant (un second
    consommateur sur WASAPI peut renvoyer du silence)."""
    import sounddevice as sd
    import yaml
    from core.listener import Listener
    dev = micro_choisi()
    essais = [dev, None] if dev is not None else [None]
    derniere = None
    for d in essais:
        try:
            info = sd.query_devices(d, "input")
            if d is not None and not getattr(enregistre_micro, "_annonce", False):
                print(f"     micro utilisé : [{d}] {info['name']}")
                enregistre_micro._annonce = True
            sr = int(info["default_samplerate"])
            rec = sd.rec(int(secondes * sr), samplerate=sr, device=d,
                         channels=min(int(info["max_input_channels"]), 2), dtype="float32")
            sd.wait()
            return vers_16k(rec.mean(axis=1), sr)
        except Exception as e:
            derniere = e
    raise RuntimeError(f"micro inaccessible : {derniere}")


def enregistre_wake(dossier, enregistreur=enregistre_micro, demande=input):
    """Guide l'enregistrement et écrit un manifest.json. `enregistreur` et
    `demande` sont injectables : les tests n'ouvrent ni micro ni clavier."""
    import json
    import soundfile as sf
    os.makedirs(dossier, exist_ok=True)
    manifest = []

    def prise(nom, secondes, kind, texte, tag, consigne):
        while True:
            demande(f"\n  {consigne}\n     « {texte} »   [Entrée, puis parle dès que GO s'affiche] "
                    if texte else f"\n  {consigne}   [Entrée pour lancer] ")
            print("     GO" if texte else "     ... silence ...")
            audio = enregistreur(secondes)
            if kind != "bruit" and rms(audio) < 0.004:
                print("     trop faible (micro coupé ? trop loin ?) — on recommence")
                continue
            sf.write(os.path.join(dossier, nom), audio, SR)
            manifest.append({"file": nom, "kind": kind, "texte": texte, "tag": tag})
            with open(os.path.join(dossier, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=1)
            return

    print("\n== ENREGISTREMENT ==")
    print(f"  {len(PROTOCOLE_POS)} prises « Nova », {len(PROTOCOLE_NEG)} phrases sans le mot, "
          f"{SEC_BRUIT:.0f} s de silence. Environ 5 minutes.")
    print("  Ferme Nova avant. Les fichiers restent dans essais_alkove/ (ignoré par git).")
    demande("  Parle comme tu parles à Nova, pas plus fort. [Entrée pour commencer] ")
    for i, (texte, tag) in enumerate(PROTOCOLE_POS):
        consigne = ("à distance normale" if tag == "normal"
                    else "DEPUIS LE FOND DE LA PIÈCE, comme si Nova dormait loin de toi")
        role = " (sert à calibrer Spot)" if i < N_ENROL else ""
        prise(f"pos_{i:02d}_{tag}.wav", SEC_POS, "pos", texte, tag,
              f"Prise {i + 1}/{len(PROTOCOLE_POS)}, {consigne}{role}")
    for i, texte in enumerate(PROTOCOLE_NEG):
        prise(f"neg_{i:02d}.wav", SEC_NEG, "neg", texte, "normal",
              f"Phrase {i + 1}/{len(PROTOCOLE_NEG)} : lis-la normalement, sans appeler Nova")
    prise("bruit.wav", SEC_BRUIT, "bruit", "", "normal",
          f"Ne dis RIEN pendant {SEC_BRUIT:.0f} s (la pièce comme d'habitude : ventilo, clavier...)")
    print(f"\n  {len(manifest)} fichiers dans {dossier}")


def evalue_wake_reel(alkove, modeles, dossier):
    """Spot (non calibré, puis calibré sur tes 3 premières prises) contre la
    veille actuelle, sur TES enregistrements."""
    import json
    import soundfile as sf
    import yaml
    from core.wake import WakeDetector

    chemin = os.path.join(dossier, "manifest.json")
    if not os.path.exists(chemin):
        print(f"\n  Aucun enregistrement dans {dossier} : lance d'abord --enregistre.")
        return
    manifest = json.load(open(chemin, encoding="utf-8"))

    def charge(m):
        x, sr = sf.read(os.path.join(dossier, m["file"]), dtype="float32")
        return vers_16k(x if x.ndim == 1 else x[:, 0], sr)

    print("\n== WAKE WORD, TA VOIX ==")
    pos = [m for m in manifest if m["kind"] == "pos"]
    enrol, test_pos = pos[:N_ENROL], pos[N_ENROL:]
    neg = [m for m in manifest if m["kind"] == "neg"]
    bruit = [m for m in manifest if m["kind"] == "bruit"]
    print(f"  {len(pos)} prises « Nova » ({len(enrol)} pour calibrer, {len(test_pos)} pour tester), "
          f"{len(neg)} phrases sans le mot, {len(bruit)} silence")

    lex = alkove.Lex(modeles)
    mot = lex.compile("Nova", "fr")
    mot_cal, avert = None, []
    if len(enrol) == N_ENROL:
        enr = alkove.Enroller(modeles, mot)
        sil = np.zeros(SR, dtype=np.float32)
        for m in enrol:
            enr.push(np.concatenate([sil, charge(m), sil]))
        try:
            mot_cal, prises, avert = enr.result()
            print(f"  Calibrage : {len(prises)} prise(s) entendue(s) sur {N_ENROL}, "
                  f"seuils {mot_cal.thresholds}")
            for a in avert:
                print(f"    avertissement : {a.get('message', a)}")
        except Exception as e:
            print(f"  Calibrage impossible ({e}) : seul Spot non calibré est testé.")
    else:
        print(f"  Moins de {N_ENROL} prises : pas de calibrage.")

    cfg = yaml.safe_load(open(os.path.join(RACINE, "config.yaml"), encoding="utf-8"))
    wk = cfg.get("wake", {})
    detecteur = WakeDetector(cfg.get("name", "Nova"), wk.get("triggers"), wk.get("variants"))
    whisper, dispositif = charge_whisper_veille()
    rng = np.random.default_rng(0)
    print(f"  Whisper small sur {dispositif}")

    def exec_spot(m, mot_):
        a = avec_marges(charge(m), rng)
        vu, score, _ = spot_detecte(alkove, modeles, mot_, a, "anywhere")
        return vu, f"score {score:6.2f}"

    def exec_whisper(m, _):
        vu, texte, _ = veille_actuelle(whisper, detecteur, avec_marges(charge(m), rng))
        return vu, f"entendu {texte[:46]!r}"

    methodes = [("Whisper small + WakeDetector (actuel)", exec_whisper, None),
                ("Spot non calibré", exec_spot, mot)]
    if mot_cal is not None:
        methodes.append(("Spot calibré sur toi", exec_spot, mot_cal))

    groupes = [("« Nova » près", [m for m in test_pos if m["tag"] == "normal"], True),
               ("« Nova » loin", [m for m in test_pos if m["tag"] == "loin"], True),
               ("sans le mot", neg, False)]
    print(f"\n  {'':38}" + "".join(f"{g[0]:>18}" for g in groupes))
    details = []
    for nom, f, mot_ in methodes:
        cases = ""
        for g, items, attendu in groupes:
            ok = 0
            for m in items:
                vu, info = f(m, mot_)
                ok += (vu == attendu)
                if vu != attendu:
                    details.append(f"[{nom[:24]:24}] {g:14} {m['texte']!r} -> {info}")
            cases += f"{ok:>11}/{len(items):<6}"
        print(f"  {nom:38}{cases}")
    print("  (bon / total : pour « Nova » = détecté, pour « sans le mot » = NON déclenché)")

    for b in bruit:
        a = charge(b)
        for nom, mot_ in (("non calibré", mot), ("calibré", mot_cal)):
            if mot_ is None:
                continue
            ecoute = alkove.Listener(modeles, [mot_], context="anywhere")
            n = sum(len(h.wakes) for i in range(0, len(a), CHUNK) for h in ecoute.push(a[i:i + CHUNK]))
            print(f"  Spot {nom} sur {len(a) / SR:.0f} s de TA pièce : {n} déclenchement(s)")
    print(f"\n  Erreurs ({len(details)}) :")
    for d in details:
        print(f"    {d}")


# ---------------------------------------------------------------------------
def main():
    p = argparse.ArgumentParser(description="Banc d'essai Alkove (wake word, barge-in).")
    p.add_argument("--wake", action="store_true")
    p.add_argument("--barge", action="store_true")
    p.add_argument("--live", action="store_true")
    p.add_argument("--enregistre", action="store_true",
                   help="enregistre TA voix disant « Nova » (guidé, ~5 min) puis évalue")
    p.add_argument("--reel", action="store_true",
                   help="évalue les enregistrements déjà faits (--enregistre)")
    p.add_argument("--voix-dir", default=VOIX_DIR, help="dossier des enregistrements")
    p.add_argument("--micro", help="micro à utiliser : morceau de nom (« biro ») ou index "
                                   "(voir lister_micros.py). Défaut : celui de config.yaml")
    p.add_argument("--alkove-dir", help="dossier d'un `pip install alkove --target`")
    p.add_argument("--alkove-cache", help="dossier des modèles Alkove (défaut : cache d'Alkove)")
    p.add_argument("--seed", type=int, default=20261025)
    a = p.parse_args()
    if not (a.wake or a.barge or a.live or a.enregistre or a.reel):
        a.wake = a.barge = True

    os.makedirs(SORTIE, exist_ok=True)
    alkove, modeles = charge_alkove(a.alkove_dir, a.alkove_cache)
    print(f"alkove {alkove.__version__}, 5 modèles chargés")
    rng = np.random.default_rng(a.seed)
    global MICRO
    MICRO = a.micro
    if a.enregistre:
        enregistre_wake(a.voix_dir)
    if a.enregistre or a.reel:
        evalue_wake_reel(alkove, modeles, a.voix_dir)
    if a.wake:
        test_wake(alkove, modeles, rng)
    if a.barge:
        test_barge(alkove, modeles, rng)
    if a.live:
        test_live(alkove, modeles)


if __name__ == "__main__":
    main()
