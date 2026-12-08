"""
Enrôlement de ta voix pour le barge-in (empreinte Alkove Timbre).

Le barge-in ne coupe Nova que si c'est TOI qui parles : sur haut-parleurs, le
micro entend aussi sa voix, et sans empreinte elle se couperait elle-même.

    python enroll_voice.py                         # 20 s lues au micro de config.yaml
    python enroll_voice.py --micro biro            # un autre micro (nom ou index)
    python enroll_voice.py --depuis essais_alkove/voix
                                                   # réutilise tes prises du banc

Enrôle-toi sur le micro que Nova utilise RÉELLEMENT : une empreinte faite sur un
autre micro reconnaît mal (l'ancienne, faite sur le micro intégré, ne te
reconnaissait plus du tout une fois passé au BIRO). Ferme Nova avant d'enregistrer.

Écrit voice_profile.json (donnée personnelle, ignorée par git), puis active dans
config.yaml :   barge_in: enabled: true
"""

import argparse
import json
import os

import numpy as np

from core import voiceprint as vp

SR = 16000
DUREE = 20

TEXTE = (
    "Ce matin j'ai pris le train de huit heures, il était presque vide. "
    "J'ai relu mes notes de probabilités, puis j'ai écouté un peu de musique. "
    "Ce soir je dois finir le rapport, ranger mes fichiers et répondre à deux messages. "
    "Si tout va bien, je regarderai un film avant de dormir."
)


def _vers_16k(x, sr):
    from scipy.signal import resample_poly
    from math import gcd
    if sr == SR:
        return x.astype(np.float32)
    g = gcd(SR, sr)
    return resample_poly(x, SR // g, sr // g).astype(np.float32)


def _micro(motif):
    """Index du micro : --micro (nom ou index), sinon celui que Nova choisit."""
    import sounddevice as sd
    if motif:
        if str(motif).isdigit():
            return int(motif)
        apis = sd.query_hostapis()
        trouves = [(i, d) for i, d in enumerate(sd.query_devices())
                   if d["max_input_channels"] > 0 and motif.lower() in d["name"].lower()]
        if not trouves:
            raise SystemExit(f"Aucun micro ne contient « {motif} » : lance python lister_micros.py")
        trouves.sort(key=lambda t: "WASAPI" not in apis[t[1]["hostapi"]]["name"])
        return trouves[0][0]
    import yaml
    from core.listener import Listener
    cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    return Listener.__new__(Listener)._resolve_device(cfg.get("mic", {}))


def enregistre(secondes, micro):
    """Au taux natif du micro, puis 16 kHz mono : WASAPI refuse souvent 16 kHz."""
    import sounddevice as sd
    info = sd.query_devices(micro, "input")
    sr = int(info["default_samplerate"])
    print(f"   micro : {info['name']}")
    rec = sd.rec(int(secondes * sr), samplerate=sr, device=micro,
                 channels=min(int(info["max_input_channels"]), 2), dtype="float32")
    sd.wait()
    return _vers_16k(rec.mean(axis=1), sr)


def depuis_prises(dossier):
    """Tes phrases enregistrées par `essai_alkove.py --enregistre` (même micro que
    Nova, voix naturelle) : ~30 à 50 s, mieux qu'une lecture de 20 s."""
    import soundfile as sf
    manifest = json.load(open(os.path.join(dossier, "manifest.json"), encoding="utf-8"))
    morceaux = []
    for m in manifest:
        if m["kind"] == "neg" or (m["kind"] == "pos" and m["tag"] == "normal"):
            x, sr = sf.read(os.path.join(dossier, m["file"]), dtype="float32")
            morceaux.append(_vers_16k(x if x.ndim == 1 else x[:, 0], sr))
    if not morceaux:
        raise SystemExit(f"Aucune prise utilisable dans {dossier}")
    return np.concatenate(morceaux)


def main():
    p = argparse.ArgumentParser(description="Enrôlement de ta voix pour le barge-in.")
    p.add_argument("--micro", help="micro à utiliser (morceau de nom ou index)")
    p.add_argument("--depuis", help="dossier de prises de essai_alkove.py --enregistre")
    a = p.parse_args()

    if not vp.available():
        raise SystemExit("Alkove ou ses modèles manquent : pip install -r requirements.txt "
                         "(et models/alkove/ doit contenir les fichiers .alk)")

    if a.depuis:
        audio = depuis_prises(a.depuis)
        print(f"{len(audio) / SR:.0f} s de ta voix depuis {a.depuis}")
    else:
        micro = _micro(a.micro)
        print("=" * 64)
        print(" Enrôlement de ta voix (barge-in). Ferme Nova avant.")
        print("=" * 64)
        print(f"Quand GO s'affiche, lis ce texte NORMALEMENT ({DUREE} s) :\n")
        print(f"   {TEXTE}\n")
        input("Entrée quand tu es prêt... ")
        print(">>> GO")
        audio = enregistre(DUREE, micro)

    if float(np.abs(audio).max()) < 0.02:
        raise SystemExit("Son trop faible : vérifie le micro (coupé ? mauvais micro ?).")

    # Seule la PAROLE compte : une empreinte qui contient du silence finit par
    # reconnaître le silence — et donc l'écho de Nova une fois écrasé par Focus.
    voix = vp.voix_seule(audio)
    print(f"Parole retenue : {len(voix) / SR:.1f} s sur {len(audio) / SR:.1f} s enregistrées")
    if len(voix) < 8 * SR:
        raise SystemExit("Moins de 8 s de parole : parle plus longtemps, ou plus près du micro.")
    empreinte = vp.enrole(voix, filtrer=False)

    # Cohérence : les deux moitiés de ta parole doivent se reconnaître.
    # Si non, l'enregistrement est mauvais (deux voix, musique, coupures).
    import alkove
    moitie = len(voix) // 2
    t = alkove.Timbre(vp.charge_modeles())
    meme, score = alkove.Timbre.verify(t.embed(voix[:moitie]), t.embed(voix[moitie:]),
                                       level="strict")
    print(f"Cohérence de l'enregistrement : {score:.2f} ({'bonne' if meme else 'MAUVAISE'})")
    if not meme:
        raise SystemExit("Les deux moitiés ne se ressemblent pas : recommence au calme, "
                         "seul, sans musique.")

    if vp.reconnait_le_silence(empreinte, audio):
        raise SystemExit("Cette empreinte reconnaît le SILENCE de ta pièce : Nova se couperait "
                         "sur son propre écho. Recommence plus près du micro, au calme.")
    print("Contrôle : l'empreinte rejette bien le silence de ta pièce.")

    chemin = vp.save_profile(empreinte, duree_s=round(len(voix) / SR, 1))
    print(f"Empreinte enregistrée : {chemin}")
    print("Active dans config.yaml :  barge_in: enabled: true")


if __name__ == "__main__":
    main()
