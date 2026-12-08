"""
Banc d'essai des voix — compare plusieurs moteurs TTS sur les MÊMES phrases.

Pourquoi ce script : la voix de Nova est jugée peu naturelle, et ce n'est pas un
réglage. `voices-v1.0.bin` contient 50 voix dont **une seule française**
(`ff_siwis`) — contre 20 en anglais américain. Nova est donc déjà au plafond de
ce que Kokoro sait faire en français : il faut changer de moteur, pas de
paramètre. Reste à savoir lequel, et ça se tranche à l'oreille, pas sur une
fiche technique.

    python essai_voix.py                 # tous les moteurs disponibles
    python essai_voix.py --liste         # ce qui est dispo, sans rien synthétiser
    python essai_voix.py --moteurs kokoro,f5
    python essai_voix.py --langues fr    # ignorer les voix anglaises

Sortie dans `essais_voix/` (ignoré par git) : un dossier par voix, une phrase
par fichier, plus un `TOUT.wav` qui les enchaîne — c'est celui-là qu'on écoute.
Et `resultats.md` avec les temps de synthèse.

Deux choses que ce banc mesure et qu'on oublie en écoutant des démos :

1. **La latence.** Pour un assistant vocal, un moteur magnifique qui met deux
   secondes à démarrer est inutilisable. Le tableau donne le facteur temps réel
   (temps de synthèse ÷ durée audio) : sous 1, le moteur produit plus vite que
   la lecture, donc le pipeline par phrases de Nova tient.
2. **Le besoin du dictionnaire de prononciation.** La table `pronunciation:` de
   `config.yaml` est une béquille écrite POUR Kokoro. La phrase « prononciation »
   est synthétisée deux fois, brute et corrigée : si un moteur dit correctement
   « Opera GX » et « ESILV » tout seul, la béquille disparaît avec lui.

Mise en garde sur les temps : **comparer des familles de moteurs dans un même
run fausse la mesure.** F5 charge torch et un contexte CUDA qui ralentissent
ensuite les inférences Kokoro sur CPU — les mêmes voix mesurées à 0,44-0,56x
seules montaient à 0,77-1,34x après un passage de F5. Pour des chiffres
comparables, lancer une famille à la fois (`--moteurs kokoro`, puis `--moteurs f5`).

Les phrases passent par le vrai pipeline de Nova (`core.text_utils.
clean_for_speech`), pas par du texte propre : la comparaison porte sur ce que
les moteurs reçoivent réellement en production.

Aucun moteur payant ici. Tout ce qui tourne par défaut est local et gratuit.
"""

import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
SORTIE = os.path.join(ROOT, "essais_voix")
sys.path.insert(0, ROOT)

SR_COMMUN = 24000          # tout est ramené là pour le TOUT.wav

# Nombre d'étapes de débruitage de F5. C'est LE levier qui décide si ce moteur
# est utilisable : à 32 (défaut du modèle) il synthétise plus lentement qu'il ne
# se lit, donc le pipeline par phrases de Nova prend du retard. Le baisser
# accélère proportionnellement, au prix de la qualité — d'où l'option, pour
# trancher à l'oreille plutôt qu'au principe.
F5_NFE = 32


# ---------------------------------------------------------------------------
# Les phrases
# ---------------------------------------------------------------------------
# Chaque entrée : (slug, texte, appliquer_les_corrections_de_prononciation).
# Elles ne sont pas décoratives — chacune attaque un défaut connu.
PHRASES = {
    "fr": [
        # La plus fréquente de toutes, et la seule que le cache TTS garde
        # (phrases <= 80 caractères). On l'entend vingt fois par jour.
        ("1_confirmation", "J'ai ouvert TD3.pdf.", True),
        # Chiffres et pourcentage — copiée telle quelle depuis nova.log.
        ("2_chiffres", "Luminosité réglée à 45 %.", True),
        # Intonation montante : beaucoup de moteurs lisent une question
        # comme une affirmation, ce qui sonne immédiatement faux.
        ("3_question", "Tu veux que je le ferme ?", True),
        # Phrase longue : c'est LÀ que s'entend la prosodie, les liaisons et
        # le souffle. Juger un moteur sur une confirmation de trois mots ne
        # dit rien — ils s'en sortent tous.
        ("4_longue",
         "J'ai trouvé quatre mails non lus depuis hier : deux publicités, une "
         "facture d'électricité, et un message de ton frère qui demande si tu "
         "es libre samedi après-midi.", True),
        # Le couple qui décide du sort de la table `pronunciation:`.
        ("5_prononciation_brut",
         "Breizhimic, j'ouvre Opera GX et le PDF du cours d'ESILV.", False),
        ("5_prononciation_corrige",
         "Breizhimic, j'ouvre Opera GX et le PDF du cours d'ESILV.", True),
    ],
    # Mêmes phrases en anglais. Ce n'est pas un remplissage : Kokoro a 20 voix
    # anglaises contre une française, donc « et si Nova parlait anglais ? » est
    # une vraie question. Y répondre demande d'entendre de l'ANGLAIS lu par une
    # voix anglaise — pas du français lu avec un accent.
    "en": [
        ("1_confirmation", "I've opened TD3.pdf.", False),
        ("2_chiffres", "Brightness set to 45 percent.", False),
        ("3_question", "Do you want me to close it?", False),
        ("4_longue",
         "I found four unread emails since yesterday: two ads, an electricity "
         "bill, and a message from your brother asking whether you're free on "
         "Saturday afternoon.", False),
        ("5_prononciation_brut",
         "Breizhimic, I'm opening Opera GX and the ESILV course PDF.", False),
    ],
}


# ---------------------------------------------------------------------------
# Le pipeline de Nova, réutilisé tel quel
# ---------------------------------------------------------------------------
def _config():
    """Lit config.yaml pour récupérer la table de prononciation réelle."""
    try:
        import yaml
        with open(os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception as e:
        print(f"  (config.yaml illisible : {e} — corrections de prononciation ignorées)")
        return {}


_PRON = (_config().get("tts", {}) or {}).get("pronunciation", {}) or {}


def prepare(texte, corriger):
    """Applique exactement ce que Nova envoie au moteur.

    clean_for_speech vient de core/text_utils.py — le nettoyeur PARTAGÉ. On ne
    le redéfinit pas ici : c'est précisément la duplication qui avait produit
    trois bugs (chemins Windows mangés, URL épelées).
    """
    import re
    from core.text_utils import clean_for_speech
    t = clean_for_speech(texte)
    if corriger:
        for mot in sorted(_PRON, key=len, reverse=True):
            t = re.sub(rf"(?i)\b{re.escape(mot)}\b", _PRON[mot], t)
    return t


# ---------------------------------------------------------------------------
# Les moteurs
#
# Contrat d'un moteur : une fonction `charge()` qui renvoie `dire(texte) ->
# (samples float32 mono, sample_rate)`, ou lève une exception si indisponible.
# Ajouter un candidat = ajouter une entrée dans CANDIDATS, rien d'autre.
# ---------------------------------------------------------------------------
def _muet():
    """Avale ce qu'une bibliothèque écrit sur stdout/stderr sans qu'on le lui
    demande (F5 imprime son texte de référence et une barre de progression à
    chaque phrase). On ne veut voir que nos propres mesures."""
    import contextlib
    import io

    @contextlib.contextmanager
    def _ctx():
        tampon = io.StringIO()
        with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
            yield
    return _ctx()


_KOKORO = None


def _kokoro_session():
    """Une seule instance Kokoro pour toutes les voix.

    La voix n'est qu'un paramètre de `create()` : recharger les 325 Mo du modèle
    à chaque candidat coûtait une minute par voix ET faussait la mesure — les
    deux premières voix payaient la lecture disque à froid et sortaient à 1,3x
    et 2,2x là où les suivantes étaient à 0,5x. Même modèle, même texte.
    """
    global _KOKORO
    if _KOKORO is None:
        from kokoro_onnx import Kokoro
        modele = os.path.join(ROOT, "kokoro-v1.0.onnx")
        voix_bin = os.path.join(ROOT, "voices-v1.0.bin")
        if not (os.path.exists(modele) and os.path.exists(voix_bin)):
            raise FileNotFoundError("kokoro-v1.0.onnx / voices-v1.0.bin absents de la racine")
        _KOKORO = Kokoro(modele, voix_bin)
    return _KOKORO


def _kokoro(voix, langue_kokoro):
    def charge():
        k = _kokoro_session()

        def dire(texte):
            import numpy as np
            s, sr = k.create(texte, voice=voix, speed=1.0, lang=langue_kokoro)
            return np.asarray(s, dtype=np.float32), sr
        return dire
    return charge


def _f5(ref_wav, ref_texte_arg):
    """F5-TTS : clonage de voix à partir de ma_voix.wav.

    Le checkpoint français (RASPIAUDIO/F5-French-MixedSpeakers-reduced) et le
    vocodeur vocos sont déjà dans le cache HuggingFace : tout tourne hors ligne.
    Il est bâti sur F5TTS_Base (v0), pas sur le v1 par défaut de l'API — d'où le
    `model="F5TTS_Base"` explicite, sinon l'architecture ne correspond pas au
    poids chargé.
    """
    def charge():
        from huggingface_hub import snapshot_download
        from f5_tts.api import F5TTS

        if not os.path.exists(ref_wav):
            raise FileNotFoundError(f"{os.path.basename(ref_wav)} introuvable à la racine")

        # local_files_only : on ne veut RIEN télécharger à l'insu de l'utilisateur.
        # Si le modèle n'est pas en cache, on le dit et on saute ce candidat.
        dossier = snapshot_download("RASPIAUDIO/F5-French-MixedSpeakers-reduced",
                                    local_files_only=True)
        ckpt = os.path.join(dossier, "model_last_reduced.pt")
        vocab = os.path.join(dossier, "vocab.txt")

        ref_texte = ref_texte_arg or _texte_de_reference(ref_wav)
        with _muet():
            moteur = F5TTS(model="F5TTS_Base", ckpt_file=ckpt, vocab_file=vocab)
        print(f"    F5 sur {moteur.device}, nfe={F5_NFE}, référence : « {ref_texte[:55]}… »")

        def dire(texte):
            import numpy as np
            # F5 réimprime le texte de référence, le texte généré et une barre de
            # progression à CHAQUE appel : illisible sur six phrases.
            with _muet():
                wav, sr, _ = moteur.infer(ref_file=ref_wav, ref_text=ref_texte,
                                          gen_text=texte, nfe_step=F5_NFE,
                                          show_info=lambda *a, **k: None)
            return np.asarray(wav, dtype=np.float32), sr
        return dire
    return charge


def _texte_de_reference(ref_wav):
    """Transcription de ma_voix.wav, nécessaire au clonage F5.

    Priorité à `ma_voix.txt` s'il existe (tu peux le corriger à la main, ça
    améliore nettement le clonage). Sinon on transcrit avec le Whisper de Nova
    plutôt qu'avec celui de F5 : le modèle est déjà en cache, rien à télécharger.
    """
    txt = os.path.splitext(ref_wav)[0] + ".txt"
    if os.path.exists(txt):
        with open(txt, encoding="utf-8") as f:
            return f.read().strip()

    print("    Pas de ma_voix.txt : transcription avec le Whisper de Nova...")
    import librosa
    from core.transcriber import Transcriber
    audio, _ = librosa.load(ref_wav, sr=16000, mono=True)
    t = Transcriber((_config().get("stt", {}) or {}))
    texte = (t.transcribe(audio, fast=True) or "").strip()
    if texte:
        with open(txt, "w", encoding="utf-8") as f:
            f.write(texte)
        print(f"    -> écrit dans {os.path.basename(txt)} : « {texte} »")
        print("       (relis-le et corrige-le : le clonage y est très sensible)")
    return texte


def _sapi(nom_voix):
    """Voix SAPI5 de Windows via pyttsx3 — déjà installé, donc gratuit et local.

    Sert de plancher de comparaison : si un candidat ne fait pas mieux que ça,
    il n'y a aucune raison de l'intégrer.
    """
    def charge():
        import pyttsx3
        e = pyttsx3.init()
        cible = next((v for v in e.getProperty("voices") if nom_voix.lower() in v.name.lower()), None)
        if cible is None:
            raise RuntimeError(f"voix SAPI '{nom_voix}' absente du système")

        def dire(texte):
            import soundfile as sf
            import pyttsx3 as _p
            # Un moteur pyttsx3 neuf par phrase : réutiliser le même après un
            # runAndWait() se bloque une fois sur deux sous Windows.
            moteur = _p.init()
            moteur.setProperty("voice", cible.id)
            tmp = os.path.join(SORTIE, "_sapi_tmp.wav")
            moteur.save_to_file(texte, tmp)
            moteur.runAndWait()
            moteur.stop()
            s, sr = sf.read(tmp, dtype="float32", always_2d=False)
            os.remove(tmp)
            return s, sr
        return dire
    return charge


def _edge(voix):
    """edge-tts : voix neuronales de Microsoft, sans clé et sans facture.

    Gratuit, mais PAS local — le texte part chez Microsoft. C'est le seul
    candidat de cette liste qui sort de la machine, et c'est un client non
    officiel : il peut cesser de marcher du jour au lendemain. À garder en tête
    avant d'en faire le moteur principal de Nova.
    """
    def charge():
        import edge_tts  # noqa: F401  (absent -> candidat sauté)

        def dire(texte):
            import asyncio
            import edge_tts as et
            import soundfile as sf
            tmp = os.path.join(SORTIE, "_edge_tmp.mp3")
            asyncio.run(et.Communicate(texte, voix).save(tmp))
            try:
                s, sr = sf.read(tmp, dtype="float32", always_2d=False)
            finally:
                os.remove(tmp)
            return s, sr
        return dire
    return charge


# Les 15 voix féminines anglaises de Kokoro. C'est là qu'est la richesse du
# modèle : 11 américaines + 4 britanniques, contre UNE française.
VOIX_FEM_US = ["af_alloy", "af_aoede", "af_bella", "af_heart", "af_jessica",
               "af_kore", "af_nicole", "af_nova", "af_river", "af_sarah", "af_sky"]
VOIX_FEM_UK = ["bf_alice", "bf_emma", "bf_isabella", "bf_lily"]

# Voix testées AUSSI en croisé (voir plus bas). Inutile de faire les quinze :
# on prend celles qui ont plu, quitte à en ajouter après écoute.
CROISE = ["af_heart", "af_bella", "af_nicole", "af_sarah", "bf_emma"]


def _kokoro_en(voix):
    return _kokoro(voix, "en-us" if voix.startswith("af_") else "en-gb")


# (nom du dossier, langue des phrases, description, fabrique, indice d'installation)
CANDIDATS = [
    ("kokoro__ff_siwis", "fr", "Kokoro — la voix actuelle de Nova (référence)",
     _kokoro("ff_siwis", "fr-fr"), None),
    ("f5__ma_voix", "fr", "F5-TTS — clonage français sur ma_voix.wav (local, gratuit)",
     _f5(os.path.join(ROOT, "ma_voix.wav"), None),
     "modèle absent du cache : huggingface-cli download RASPIAUDIO/F5-French-MixedSpeakers-reduced"),
    ("sapi__hortense", "fr", "Windows SAPI5 français — plancher de comparaison",
     _sapi("Hortense"), None),
    ("edge__denise", "fr", "edge-tts — neuronal Microsoft, gratuit mais PAS local",
     _edge("fr-FR-DeniseNeural"), "pip install edge-tts"),
    ("edge__henri", "fr", "edge-tts — voix masculine française",
     _edge("fr-FR-HenriNeural"), "pip install edge-tts"),
    ("kokoro__am_michael", "en", "Kokoro — voix anglaise masculine (repère)",
     _kokoro("am_michael", "en-us"), None),
    ("sapi__zira", "en", "Windows SAPI5 anglais — plancher de comparaison",
     _sapi("Zira"), None),
]

# --- Scénario « Nova passe à l'anglais » : voix anglaise, phrases anglaises ---
for _v in VOIX_FEM_US + VOIX_FEM_UK:
    CANDIDATS.append((f"kokoro__{_v}", "en",
                      f"Kokoro — {_v}, féminine {'US' if _v.startswith('af_') else 'UK'}",
                      _kokoro_en(_v), None))

# --- Scénario CROISÉ : voix anglaise, phrases FRANÇAISES ---------------------
# Chez Kokoro, le timbre vient du vecteur de voix et la prononciation du
# phonémiseur : ce sont deux paramètres indépendants. Rien n'oblige donc à
# prendre la langue d'origine de la voix. Si le résultat tient la route, c'est
# de loin la meilleure issue : Nova reste entièrement française — ses 232
# phrases d'outils, le routeur d'intentions, l'interface — et seule la ligne
# `voice:` de config.yaml change. À écouter avant tout le reste.
for _v in CROISE:
    CANDIDATS.append((f"croise__{_v}", "fr",
                      f"Kokoro — {_v} (voix anglaise) lisant du FRANÇAIS",
                      _kokoro(_v, "fr-fr"), None))


# ---------------------------------------------------------------------------
# Exécution
# ---------------------------------------------------------------------------
def _reechantillonne(samples, sr):
    if sr == SR_COMMUN:
        return samples
    import librosa
    return librosa.resample(samples, orig_sr=sr, target_sr=SR_COMMUN)


def joue_un_candidat(nom, langue, description, fabrique):
    """Synthétise toutes les phrases pour un candidat. Renvoie ses mesures."""
    import numpy as np
    import soundfile as sf

    dossier = os.path.join(SORTIE, nom)
    os.makedirs(dossier, exist_ok=True)
    dire = fabrique()

    # Chauffe, NON comptée. Sans elle, le premier appel porte le chargement des
    # poids sur GPU et l'allocation CUDA : F5 mesurait 1,20x (donc « trop lent
    # pour le pipeline ») au lieu de 0,85x. Nova, elle, charge son moteur une
    # fois au démarrage — c'est le régime chaud qui compte.
    try:
        dire("Bonjour.")
    except Exception:
        pass          # un moteur qui échoue ici échouera visiblement juste après

    morceaux, total_synthese, total_audio = [], 0.0, 0.0
    for slug, texte, corriger in PHRASES[langue]:
        prepare_txt = prepare(texte, corriger)
        t0 = time.time()
        samples, sr = dire(prepare_txt)
        duree_synthese = time.time() - t0

        sf.write(os.path.join(dossier, f"{slug}.wav"), samples, sr)
        total_synthese += duree_synthese
        total_audio += len(samples) / sr
        morceaux.append(_reechantillonne(samples, sr))
        morceaux.append(np.zeros(int(SR_COMMUN * 0.6), dtype=np.float32))  # respiration
        print(f"    {slug:26} {duree_synthese:5.2f} s de synthèse")

    # LE fichier à écouter : toutes les phrases d'affilée, une voix par fichier.
    sf.write(os.path.join(dossier, "TOUT.wav"),
             np.concatenate(morceaux).astype(np.float32), SR_COMMUN)

    return {"nom": nom, "langue": langue, "description": description,
            "synthese": total_synthese, "audio": total_audio,
            "ftr": total_synthese / total_audio if total_audio else float("nan")}


def ecris_resultats(mesures, sautes):
    lignes = [
        "# Banc d'essai des voix",
        "",
        "Écoute le `TOUT.wav` de chaque dossier : c'est la même série de phrases",
        "partout, passée par le vrai nettoyage de Nova.",
        "",
        "**FTR** = facteur temps réel (synthèse ÷ durée audio). Sous 1, le moteur",
        "produit plus vite que la lecture : le pipeline par phrases de Nova tient,",
        "la voix démarre dès la première phrase. Au-dessus, la voix prend du retard",
        "et le pipeline ne sert plus à rien.",
        "",
        "| Voix | Langue | FTR | Synthèse | Audio | |",
        "|---|---|---|---|---|---|",
    ]
    for m in sorted(mesures, key=lambda x: x["ftr"]):
        verdict = "temps réel" if m["ftr"] < 1 else "trop lent pour le pipeline"
        lignes.append(f"| `{m['nom']}` | {m['langue']} | **{m['ftr']:.2f}** | "
                      f"{m['synthese']:.1f} s | {m['audio']:.1f} s | {verdict} |")
    if sautes:
        lignes += ["", "## Candidats sautés", ""]
        for nom, raison in sautes:
            lignes.append(f"- `{nom}` — {raison}")
    lignes += ["", "## Ce qu'il faut écouter", "",
               "1. **La phrase longue.** Une confirmation de trois mots ne dit rien :",
               "   tous les moteurs s'en sortent. La prosodie et les liaisons",
               "   s'entendent sur la phrase 4.",
               "2. **La question (phrase 3).** L'intonation monte-t-elle ?",
               "3. **Les deux phrases 5.** Si `brut` sonne aussi bien que `corrige`,",
               "   la table `pronunciation:` de config.yaml devient inutile avec ce",
               "   moteur — c'est de la maintenance en moins.",
               "4. **Le FTR**, avant de tomber amoureux d'une voix trop lente.", ""]
    chemin = os.path.join(SORTIE, "resultats.md")
    with open(chemin, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lignes))
    return chemin


def main():
    global F5_NFE          # doit précéder toute lecture du nom dans la fonction
    p = argparse.ArgumentParser(description="Compare des moteurs TTS sur les phrases de Nova.")
    p.add_argument("--moteurs", help="filtre sur le nom, séparés par des virgules (ex: kokoro,f5)")
    p.add_argument("--langues", default="fr,en", help="fr, en, ou fr,en (défaut)")
    p.add_argument("--liste", action="store_true", help="montrer les candidats sans rien synthétiser")
    p.add_argument("--f5-nfe", type=int, default=F5_NFE,
                   help=f"étapes de débruitage F5 (défaut {F5_NFE}) ; baisser accélère, dégrade un peu")
    args = p.parse_args()
    F5_NFE = args.f5_nfe

    langues = [x.strip() for x in args.langues.split(",") if x.strip()]
    filtres = [x.strip().lower() for x in (args.moteurs or "").split(",") if x.strip()]
    choisis = [c for c in CANDIDATS
               if c[1] in langues and (not filtres or any(f in c[0].lower() for f in filtres))]

    if not choisis:
        print("Aucun candidat ne correspond aux filtres.")
        return 1

    os.makedirs(SORTIE, exist_ok=True)
    mesures, sautes = [], []

    for nom, langue, description, fabrique, indice in choisis:
        print(f"\n[{nom}]  {description}")
        if args.liste:
            try:
                fabrique()
                print("    disponible")
            except Exception as e:
                print(f"    INDISPONIBLE : {type(e).__name__}: {e}")
                if indice:
                    print(f"    -> {indice}")
            continue
        try:
            mesures.append(joue_un_candidat(nom, langue, description, fabrique))
        except Exception as e:
            raison = f"{type(e).__name__}: {e}"
            print(f"    SAUTÉ : {raison}")
            if indice:
                print(f"    -> {indice}")
            sautes.append((nom, raison + (f" ({indice})" if indice else "")))

    if args.liste:
        return 0
    if not mesures:
        print("\nAucun moteur n'a produit de son.")
        return 1

    chemin = ecris_resultats(mesures, sautes)
    print(f"\n{len(mesures)} voix synthétisées dans {SORTIE}")
    print(f"Tableau des temps : {chemin}")
    print("\nÉcoute les TOUT.wav :")
    for m in sorted(mesures, key=lambda x: x["ftr"]):
        print(f"  {m['ftr']:5.2f}x  {os.path.join(SORTIE, m['nom'], 'TOUT.wav')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
