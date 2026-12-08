"""
Empreinte vocale pour le barge-in : n'interrompre Nova que si c'est TOI qui parles,
même sur haut-parleurs (où le micro entend aussi la voix de Nova).

Moteur : Alkove (modèles embarqués dans models/alkove/, aucun réseau)
  - Timbre : empreinte de ta voix, comparée à ce que le micro entend ;
  - Focus  : garde ta voix et écrase le reste (l'écho de Nova surtout) AVANT
             la comparaison. Mesuré : écho de Nova -17 dB avec ton empreinte.

Remplace resemblyzer, qui ne marchait pas : il décidait sur 0,8 s de parole, durée
à laquelle l'utilisateur ne scorait que 0,61 pour un seuil de 0,75 — il ne
reconnaissait personne, Nova comprise, et l'utilisateur non plus (0/6 en test
réel). Détail et mesures : docs/plan-barge-in.md.

Deux règles qui ont chacune coûté un faux résultat pendant les essais :
  - niveau `strict`, jamais `balanced` : `balanced` adapte son seuil à la
    quantité de voix et accepte une voix étrangère à 0,30 sur 1,5 s ;
  - Timbre exige 1,5 s d'audio au minimum : en dessous, `verify` répond non.

Si quoi que ce soit manque (Alkove, modèles, profil, profil d'une autre version
de Timbre), Verifier.ok vaut False et Verifier.raison dit pourquoi. verify()
répond alors NON : c'est à l'appelant de désactiver le barge-in, jamais de
retomber en silence sur le VAD seul — celui-ci coupe Nova sur sa propre voix.
"""

import json
import logging
import os
import time

import numpy as np

log = logging.getLogger(__name__)

_RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELES_DIR = os.path.join(_RACINE, "models", "alkove")
PROFIL_DEFAUT = os.path.join(_RACINE, "voice_profile.json")
SR = 16000
DUREE_MIN_S = 1.5                 # en dessous, Timbre ne sait pas répondre
_NOMS = ("focus", "cue", "timbre")   # alkove refuse Focus si Cue n'est pas chargé

_modeles = None


def charge_modeles():
    """Modèles Alkove depuis models/alkove/ (singleton). Lève si indisponibles."""
    global _modeles
    if _modeles is None:
        import alkove
        _modeles = alkove.Models.load(list(_NOMS), dir=MODELES_DIR)
    return _modeles


def available() -> bool:
    """True si Alkove est installé et ses modèles chargeables."""
    try:
        charge_modeles()
        return True
    except Exception:
        return False


FENETRE = 512                     # 32 ms : la taille imposée par Silero


def voix_seule(audio_f32_16k, proba=None, seuil=0.5, marge=3):
    """Ne garde que les fenêtres de 32 ms où le VAD entend de la parole (plus
    `marge` fenêtres autour, pour ne pas rogner les attaques de syllabes).

    Indispensable à l'enrôlement. Une empreinte faite sur des prises brutes —
    ~40 % de silence et de bruit de pièce — devient en partie celle DU SILENCE.
    Or l'écho de Nova, une fois écrasé par Focus, ressemble justement à du
    silence : en rejouant le test live, une telle empreinte acceptait l'écho à
    0,55-0,64 et Nova se coupait seule. Sur la même voix rognée : écho à 0,00.

    `proba` : fonction fenêtre -> probabilité de parole (Silero par défaut ;
    injectable pour les tests)."""
    x = np.asarray(audio_f32_16k, dtype=np.float32)
    if proba is None:
        from core.vad import SileroVAD
        proba = SileroVAD().probability
    n = len(x) // FENETRE
    if n == 0:
        return x[:0]
    parole = np.array([proba(x[i * FENETRE:(i + 1) * FENETRE]) > seuil for i in range(n)])
    garde = parole.copy()
    for d in range(1, marge + 1):
        garde[d:] |= parole[:-d]
        garde[:-d] |= parole[d:]
    return np.concatenate([x[i * FENETRE:(i + 1) * FENETRE] for i in range(n) if garde[i]]
                          or [x[:0]])


def enrole(audio_f32_16k, filtrer=True, proba=None):
    """Empreinte (alkove.Voiceprint) de ta voix, 16 kHz mono.

    filtrer=True (défaut) : seules les fenêtres de parole comptent (voix_seule) ;
    il en faut au moins DUREE_MIN_S secondes."""
    import alkove
    x = voix_seule(audio_f32_16k, proba=proba) if filtrer else np.asarray(audio_f32_16k, np.float32)
    if len(x) < int(DUREE_MIN_S * SR):
        raise ValueError(f"au moins {DUREE_MIN_S} s de PAROLE sont nécessaires "
                         f"({len(x) / SR:.1f} s entendues)")
    return alkove.Timbre(charge_modeles()).embed(x)


def reconnait_le_silence(empreinte, audio_f32_16k, proba=None):
    """True si l'empreinte accepte les passages SANS parole de cet enregistrement
    (ou, à défaut, un bruit de pièce synthétique au même niveau). Une empreinte qui
    reconnaît le silence reconnaîtra l'écho de Nova écrasé par Focus : à refuser."""
    import alkove
    x = np.asarray(audio_f32_16k, dtype=np.float32)
    if proba is None:
        from core.vad import SileroVAD
        proba = SileroVAD().probability
    n = len(x) // FENETRE
    calme = [x[i * FENETRE:(i + 1) * FENETRE] for i in range(n)
             if proba(x[i * FENETRE:(i + 1) * FENETRE]) < 0.2]
    t = alkove.Timbre(charge_modeles())
    essais = []
    if len(calme) * FENETRE >= int(DUREE_MIN_S * SR):
        essais.append(np.concatenate(calme)[:int(3 * SR)])
    niveau = float(np.sqrt(np.mean(np.concatenate(calme) ** 2))) if calme else 0.003
    rng = np.random.default_rng(0)
    essais.append((rng.standard_normal(int(2 * SR)) * max(niveau, 1e-4)).astype(np.float32))
    for e in essais:
        for source in ("raw", "focus"):
            if alkove.Timbre.verify(empreinte, t.embed(e, source=source), level="strict")[0]:
                return True
    return False


def save_profile(empreinte, path: str = None, duree_s: float = None) -> str:
    path = path or PROFIL_DEFAUT
    import alkove
    donnees = {"alkove": alkove.__version__, "enrole_le": time.strftime("%Y-%m-%d %H:%M"),
               "duree_s": duree_s, "empreinte": empreinte.to_json()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(donnees, f)
    return path


def load_profile(path: str = None):
    """(empreinte | None, raison). None si absent, illisible, ou enrôlé avec une
    autre version de Timbre — une empreinte ne vaut que pour sa version."""
    path = path or PROFIL_DEFAUT
    if not os.path.isabs(path):
        # Relatif à la racine du projet, pas au dossier courant : Nova démarre
        # depuis VS Code, depuis lancer_nova.vbs ou un raccourci, pas toujours ici.
        path = os.path.join(_RACINE, path)
    if not os.path.exists(path):
        return None, f"pas d'empreinte ({os.path.basename(path)}) : lance python enroll_voice.py"
    try:
        import alkove
        with open(path, encoding="utf-8") as f:
            donnees = json.load(f)
        emp = alkove.Voiceprint.from_json(donnees["empreinte"])
    except Exception as e:
        return None, f"empreinte illisible ({e}) : relance python enroll_voice.py"
    if emp is None:
        return None, ("empreinte faite avec une autre version d'Alkove "
                      f"({donnees.get('alkove')}) : relance python enroll_voice.py")
    return emp, ""


def prepare_barge_in(cfg_barge, fabrique=None):
    """Décide comment le barge-in tourne, à partir de la section `barge_in` de
    config.yaml. Renvoie (actif, verificateur | None, message pour le log).

      - désactivé dans la config          -> (False, None, ...)
      - mode casque (casque: true)        -> (True, None, ...)  : VAD seul
      - sinon, empreinte disponible       -> (True, Verifier, ...)
      - sinon                             -> (False, None, raison) : DÉSACTIVÉ

    Le dernier cas est la règle de sécurité : jamais de retour silencieux au VAD
    seul, qui sur haut-parleurs coupe Nova sur son propre écho à chaque phrase.
    `fabrique` : constructeur du vérificateur (injectable pour les tests).
    """
    cfg = cfg_barge or {}
    if not cfg.get("enabled", False):
        return False, None, "désactivé dans config.yaml"
    if cfg.get("casque", False):
        return True, None, "mode casque : n'importe quelle parole coupe Nova (VAD seul)"
    try:
        v = (fabrique or Verifier)(cfg.get("profile"))
    except Exception as e:
        return False, None, f"DÉSACTIVÉ : empreinte inutilisable ({e})"
    if not getattr(v, "ok", False):
        return False, None, (f"DÉSACTIVÉ : {getattr(v, 'raison', '') or 'empreinte indisponible'}. "
                             "Sans empreinte, Nova se couperait sur sa propre voix "
                             "(au casque : barge_in.casque: true)")
    return True, v, "empreinte vocale active : seule ta voix coupera Nova"


class Verifier:
    """Charge modèles et empreinte une fois ; vérifie des fenêtres de 1,5 s."""

    def __init__(self, profile_path: str = None, level: str = "strict"):
        self.level = level
        self.ok, self.raison = False, ""
        self.empreinte = None
        try:
            import alkove
            self._alkove = alkove
            self._modeles = charge_modeles()
            self._timbre = alkove.Timbre(self._modeles)
        except Exception as e:
            self.raison = f"Alkove ou ses modèles indisponibles ({e})"
            return
        self.empreinte, self.raison = load_profile(profile_path)
        self.ok = self.empreinte is not None

    def nouveau_focus(self):
        """Un flux Focus réglé sur ton empreinte : à alimenter bloc par bloc.
        Un par surveillance — son état interne suit le flux audio."""
        return self._alkove.Processor(self._modeles, focus=True, cue=False,
                                      voiceprint=self.empreinte)

    def verify(self, audio_f32_16k, source: str = "focus") -> bool:
        """True si la fenêtre est ta voix. `source` : "focus" pour une sortie de
        Focus (le cas du barge-in), "raw" pour de l'audio brut du micro."""
        return self.verify_score(audio_f32_16k, source)[0]

    def verify_score(self, audio_f32_16k, source: str = "focus"):
        """(c'est toi ?, score). Le score sert au bilan de surveillance du log :
        sans lui, un barge-in qui ne se déclenche jamais ne dit pas pourquoi."""
        if not self.ok or len(audio_f32_16k) < int(DUREE_MIN_S * SR):
            return False, float("nan")
        try:
            emb = self._timbre.embed(np.asarray(audio_f32_16k, dtype=np.float32), source=source)
            meme, score = self._alkove.Timbre.verify(self.empreinte, emb, level=self.level)
            return bool(meme), float(score)
        except Exception as e:
            log.info(f"[BARGE] Vérification d'empreinte en échec : {e}")
            return False, float("nan")
