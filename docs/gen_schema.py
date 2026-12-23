# -*- coding: utf-8 -*-
"""Genere docs/nova-architecture.excalidraw.

    python docs/gen_schema.py            # reecrit le schema a cote de ce fichier

Le schema doit suivre chaque modification importante du code (cf. README).
Le maintenir a la main voudrait dire editer ~5 000 lignes de JSON : on decrit
donc la mise en page ici, en une centaine de lignes lisibles, et on regenere.

Ce que le generateur garantit, et qu'une edition manuelle rate facilement :
  - id, seed et versionNonce uniques par construction ;
  - liaisons posees dans les DEUX sens (containerId <-> boundElements,
    startBinding/endBinding <-> boundElements) — Excalidraw repare les champs
    optionnels manquants au chargement, mais pas une structure incoherente ;
  - points de fleche RELATIFS a x/y, le premier toujours [0, 0] ;
  - verification complete avant ecriture (voir la fin du fichier).

La graine aleatoire est fixe : regenerer sans rien changer redonne un fichier
identique, donc un diff git vide.

Pour verifier la geometrie a l'oeil (chevauchements, texte traverse par une
fleche), rendre le JSON en image : la validation structurelle ne voit pas ca.
"""
import json
import os
import random
import sys

random.seed(20260908)          # reproductible : regenerer ne change pas le fichier
_used_nonces = set()
ELEMENTS = []
BY_ID = {}


def _nonce():
    while True:
        n = random.randint(1, 2_147_483_647)
        if n not in _used_nonces:
            _used_nonces.add(n)
            return n


# --- palette ---------------------------------------------------------------
BLEU   = ("#1971c2", "#a5d8ff")   # 1. entree audio
JAUNE  = ("#e8590c", "#ffec99")   # 2. bascule
VERT   = ("#2f9e44", "#b2f2bb")   # court-circuit local / sortie
VIOLET = ("#6741d9", "#d0bfff")   # 3. cerveau
GRIS   = ("#495057", "#e9ecef")   # threads
NOIR   = "#1e1e1e"
MUET   = "#868e96"
ROUGE  = "#c2255c"


def box(eid, x, y, w, h, label, couleur, font=14):
    """Rectangle + son texte lie. Renvoie le rectangle."""
    stroke, fill = couleur
    rect = {
        "id": eid, "type": "rectangle", "x": x, "y": y, "width": w, "height": h,
        "angle": 0, "strokeColor": stroke, "backgroundColor": fill,
        "fillStyle": "solid", "strokeWidth": 2, "strokeStyle": "solid",
        "roughness": 1, "opacity": 100, "groupIds": [], "frameId": None,
        "roundness": {"type": 3}, "seed": _nonce(), "version": 1,
        "versionNonce": _nonce(), "isDeleted": False,
        "boundElements": [{"id": eid + "_t", "type": "text"}],
        "updated": 1, "link": None, "locked": False,
    }
    lignes = label.split("\n")
    tw = max(len(l) for l in lignes) * font * 0.55
    th = len(lignes) * font * 1.25
    # Garde-fou : un texte plus large que sa boite serait recoupe par Excalidraw.
    if tw > w - 12:
        print(f"  ATTENTION {eid}: texte {tw:.0f}px pour une boite de {w}px")
    txt = {
        "id": eid + "_t", "type": "text", "x": x + (w - tw) / 2, "y": y + (h - th) / 2,
        "width": tw, "height": th, "angle": 0, "strokeColor": NOIR,
        "backgroundColor": "transparent", "fillStyle": "solid", "strokeWidth": 2,
        "strokeStyle": "solid", "roughness": 1, "opacity": 100, "groupIds": [],
        "frameId": None, "roundness": None, "seed": _nonce(), "version": 1,
        "versionNonce": _nonce(), "isDeleted": False, "boundElements": [],
        "updated": 1, "link": None, "locked": False,
        "text": label, "originalText": label, "fontSize": font, "fontFamily": 2,
        "textAlign": "center", "verticalAlign": "middle", "lineHeight": 1.25,
        "containerId": eid,
    }
    ELEMENTS.extend([rect, txt])
    BY_ID[eid] = rect
    BY_ID[eid + "_t"] = txt
    return rect


def bande(eid, x, y, w, h, stroke):
    """Cadre pointille d'une bande (sans texte lie : le titre est un texte libre)."""
    rect = {
        "id": eid, "type": "rectangle", "x": x, "y": y, "width": w, "height": h,
        "angle": 0, "strokeColor": stroke, "backgroundColor": "transparent",
        "fillStyle": "solid", "strokeWidth": 1, "strokeStyle": "dashed",
        "roughness": 0, "opacity": 100, "groupIds": [], "frameId": None,
        "roundness": {"type": 3}, "seed": _nonce(), "version": 1,
        "versionNonce": _nonce(), "isDeleted": False, "boundElements": [],
        "updated": 1, "link": None, "locked": False,
    }
    ELEMENTS.append(rect)
    BY_ID[eid] = rect
    return rect


def texte(eid, x, y, contenu, font=12, couleur=MUET, align="left"):
    """Texte libre (containerId None)."""
    lignes = contenu.split("\n")
    el = {
        "id": eid, "type": "text", "x": x, "y": y,
        "width": max(len(l) for l in lignes) * font * 0.55,
        "height": len(lignes) * font * 1.25, "angle": 0, "strokeColor": couleur,
        "backgroundColor": "transparent", "fillStyle": "solid", "strokeWidth": 2,
        "strokeStyle": "solid", "roughness": 1, "opacity": 100, "groupIds": [],
        "frameId": None, "roundness": None, "seed": _nonce(), "version": 1,
        "versionNonce": _nonce(), "isDeleted": False, "boundElements": [],
        "updated": 1, "link": None, "locked": False,
        "text": contenu, "originalText": contenu, "fontSize": font,
        "fontFamily": 2, "textAlign": align, "verticalAlign": "top",
        "lineHeight": 1.25, "containerId": None,
    }
    ELEMENTS.append(el)
    BY_ID[eid] = el
    return el


def fleche(eid, src, dst, cote="droite", gap=6, couleur=NOIR, style="solid"):
    """Fleche liee entre deux boites. `cote` donne la face de depart."""
    a, b = BY_ID[src], BY_ID[dst]
    if cote == "droite":
        p0 = (a["x"] + a["width"], a["y"] + a["height"] / 2)
        p1 = (b["x"], b["y"] + b["height"] / 2)
    elif cote == "gauche":
        p0 = (a["x"], a["y"] + a["height"] / 2)
        p1 = (b["x"] + b["width"], b["y"] + b["height"] / 2)
    elif cote == "bas":
        p0 = (a["x"] + a["width"] / 2, a["y"] + a["height"])
        p1 = (b["x"] + b["width"] / 2, b["y"])
    else:
        raise ValueError(cote)
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    arr = {
        "id": eid, "type": "arrow", "x": p0[0], "y": p0[1],
        "width": abs(dx), "height": abs(dy), "angle": 0, "strokeColor": couleur,
        "backgroundColor": "transparent", "fillStyle": "solid", "strokeWidth": 2,
        "strokeStyle": style, "roughness": 1, "opacity": 100, "groupIds": [],
        "frameId": None, "roundness": {"type": 2}, "seed": _nonce(), "version": 1,
        "versionNonce": _nonce(), "isDeleted": False, "boundElements": [],
        "updated": 1, "link": None, "locked": False,
        "points": [[0, 0], [dx, dy]], "lastCommittedPoint": None,
        "startBinding": {"elementId": src, "focus": 0, "gap": gap},
        "endBinding": {"elementId": dst, "focus": 0, "gap": gap},
        "startArrowhead": None, "endArrowhead": "arrow",
    }
    # Liaison dans l'autre sens : sans ca, deplacer une boite laisse la fleche sur place.
    a["boundElements"].append({"id": eid, "type": "arrow"})
    b["boundElements"].append({"id": eid, "type": "arrow"})
    ELEMENTS.append(arr)
    BY_ID[eid] = arr
    return arr


def fleche_libre(eid, x, y, points, couleur=NOIR, style="solid"):
    """Fleche non liee (trajets de retour dans les marges)."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    arr = {
        "id": eid, "type": "arrow", "x": x, "y": y,
        "width": max(xs) - min(xs), "height": max(ys) - min(ys), "angle": 0,
        "strokeColor": couleur, "backgroundColor": "transparent",
        "fillStyle": "solid", "strokeWidth": 2, "strokeStyle": style,
        "roughness": 1, "opacity": 100, "groupIds": [], "frameId": None,
        "roundness": {"type": 2}, "seed": _nonce(), "version": 1,
        "versionNonce": _nonce(), "isDeleted": False, "boundElements": [],
        "updated": 1, "link": None, "locked": False,
        "points": points, "lastCommittedPoint": None,
        "startBinding": None, "endBinding": None,
        "startArrowhead": None, "endArrowhead": "arrow",
    }
    ELEMENTS.append(arr)
    BY_ID[eid] = arr
    return arr


# ===========================================================================
# TITRE
# ===========================================================================
texte("titre", 210, 24, "NOVA — du micro à la voix", font=28, couleur=NOIR)
texte("sous_titre", 210, 62,
      "Flux d'un tour de parole. Les encadrés gris à droite : threads et invariants.",
      font=13)

# --- le thread maitre, avant la bande 1 ------------------------------------
# Place au-dessus du MILIEU de la bande 1 : sa fleche vers a1 descend alors en
# diagonale a droite du titre de bande, sans le traverser.
box("m_loop", 820, 110, 320, 90,
    "_main_loop  (agent.py)\nthread maître UNIQUE\nalterne veille et conversation", JAUNE)
texte("m_note", 400, 125,
      "Un seul thread touche au micro.\nNe pas paralléliser.", font=12, couleur=ROUGE)

# ===========================================================================
# BANDE 1 — ENTREE AUDIO
# ===========================================================================
bande("bande_a", 180, 230, 1520, 250, BLEU[0])
texte("lbl_a", 200, 242, "1 · ENTRÉE AUDIO — micro → texte  ·  FRANÇAIS",
      font=16, couleur=BLEU[0])

box("a1", 210, 285, 260, 105, "Micro WASAPI\nInputStream unique,\nouvert au démarrage", BLEU)
box("a2", 510, 285, 260, 105, "Callback audio\nmuté → chunks jetés\nÀ LA SOURCE", BLEU)
box("a3", 810, 285, 260, 105, "File audio\n_read_lock\n+ _yield_request", BLEU)
box("a4", 1110, 285, 260, 105, "VAD Silero (ONNX)\nUtteranceDetector\nhystérésis 0,85 / 0,35", BLEU)
box("a5", 1410, 285, 260, 105, "Transcriber\nfaster-whisper\nsmall  ·  large-v3-turbo", BLEU)

fleche("f_a1a2", "a1", "a2")
fleche("f_a2a3", "a2", "a3")
fleche("f_a3a4", "a3", "a4")
fleche("f_a4a5", "a4", "a5")
fleche("f_ma1", "m_loop", "a1", cote="bas")

texte("n_a1", 212, 400, "jamais refermé : rouvrir après\nsd.play() renvoie des zéros", couleur=ROUGE)
texte("n_a2", 512, 400, "sinon Nova se réveille\nsur sa propre voix", couleur=ROUGE)
texte("n_a3", 812, 400, "l'écoute active est prioritaire\nsur le moniteur barge-in", couleur=ROUGE)
texte("n_a4", 1112, 400, "silence 600 ms\n→ fin d'énoncé\n(ta pause : 544 ms)")
texte("n_a5", 1412, 400, "veille : small + beam 1,\nAVEC le biais « Nova »\nconversation : large-v3-turbo")

# ===========================================================================
# BANDE 2 — BASCULE
# ===========================================================================
bande("bande_b", 180, 520, 1520, 300, JAUNE[0])
texte("lbl_b", 200, 532, "2 · BASCULE — quel régime, et faut-il le LLM ?", font=16, couleur=JAUNE[0])

box("b0", 1410, 635, 260, 80, "texte transcrit", JAUNE)
box("b1", 1080, 575, 280, 100, "_handle_wake_turn\nVEILLE\nécoute passive", JAUNE)
box("b2", 750, 575, 280, 100, "WakeDetector\nLevenshtein tolérant\n25 variantes", JAUNE)
box("b3", 440, 575, 260, 100, "_awake.set()\n→ CONVERSATION", JAUNE)

box("b4", 1080, 700, 280, 100, "_handle_conversation_turn\nCONVERSATION", JAUNE)
box("b5", 750, 700, 280, 100, "intent_router\nheure, volume, média…\nintention locale ?", VERT)
box("b6", 440, 700, 260, 100, "note_exchange()\n+ voix directe\nZÉRO TOKEN", VERT)

fleche("f_a5b0", "a5", "b0", cote="bas")
fleche("f_b0b1", "b0", "b1", cote="gauche")
fleche("f_b1b2", "b1", "b2", cote="gauche")
fleche("f_b2b3", "b2", "b3", cote="gauche")
fleche("f_b0b4", "b0", "b4", cote="gauche")
fleche("f_b4b5", "b4", "b5", cote="gauche")
fleche("f_b5b6", "b5", "b6", cote="gauche")

texte("n_b0", 1412, 725, "les DEUX régimes passent\npar la même capture (§1)")
texte("n_b5", 712, 726, "oui", font=13, couleur=VERT[0])
texte("n_b3", 442, 683, "« au revoir » fait le chemin inverse", font=11)

# ===========================================================================
# BANDE 3 — LE CERVEAU
# ===========================================================================
bande("bande_c", 180, 850, 1520, 440, VIOLET[0])
texte("lbl_c", 200, 862, "3 · LE CERVEAU — brain.chat()", font=16, couleur=VIOLET[0])

box("c1", 210, 910, 250, 110, "brain.chat(texte)\nhistorique canonique\nJAMAIS purgé", VIOLET)
box("c2", 510, 910, 290, 110, "_select_tools\nembeddings + CORE_TOOLS\nou jeu FIXE (cache Groq)", VIOLET)
box("c3", 850, 910, 300, 110,
    "_build_messages\nGroq : tool_calls standard\nOllama : _flatten_for_ollama", VIOLET)
box("c4", 1200, 910, 250, 110, "Appel LLM\nGroq (streaming)\nou Ollama", VIOLET)

box("c5", 1200, 1070, 250, 120,
    "tool_calls ?\nconfirmation destructive\n(action dite, refus d'abord)\ngarde anti-rejeu", VIOLET)
box("c6", 850, 1070, 300, 120,
    "registry.execute_tool\n83 outils · 9 plugins\nun échec dit « FAILED: »", VIOLET)
box("c7", 510, 1070, 290, 120,
    "_record_tool_result\ntrace gardée (tronquée\nà 1200 car.)", VIOLET)
box("c8", 210, 1070, 250, 120, "chain_actions ?\nreboucler ou conclure\n(phrase finale, demande\nsimple : sans relance)", VIOLET)

fleche("f_b5c1", "b5", "c1", cote="bas")
fleche("f_c1c2", "c1", "c2")
fleche("f_c2c3", "c2", "c3")
fleche("f_c3c4", "c3", "c4")
fleche("f_c4c5", "c4", "c5", cote="bas")
fleche("f_c5c6", "c5", "c6", cote="gauche")
fleche("f_c6c7", "c6", "c7", cote="gauche")
fleche("f_c7c8", "c7", "c8", cote="gauche")

texte("n_b5c1", 560, 806, "aucune intention locale", font=12, couleur=VIOLET[0])
texte("n_c4q", 1202, 868, "429 court : attend Groq (≤ 20 s)\nappel rejeté pour un null : rejoué", font=11)
texte("n_c4", 1455, 1030, "pas d'outil →\nréponse directe\n(vide → jamais muette)", font=11)

# Reboucle : sort a gauche de c8, remonte dans la marge, revient dans c1.
fleche_libre("f_reboucle", 210, 1130,
             [[0, 0], [-60, 0], [-60, -165], [0, -165]], couleur=VIOLET[0])
texte("n_reboucle", 42, 1145,
      "chain_actions :\nnouveau tour LLM,\ncatalogue réduit\nau noyau, sauf si la\ndemande est double",
      font=11, couleur=VIOLET[0])

texte("n_c", 400, 1205,
      "Budgets : max_tool_iterations · max_llm_calls_per_turn — le tour qui ne servirait qu'à dire « c'est fait » "
      "est composé localement par _conclude().\n"
      "Si le modèle devient injoignable APRÈS avoir agi, Nova renvoie ce qui a été fait — jamais « je n'arrive pas "
      "à joindre le modèle ».", font=12)

# ===========================================================================
# BANDE 4 — SORTIE
# ===========================================================================
bande("bande_d", 180, 1330, 1520, 340, VERT[0])
texte("lbl_d", 200, 1342, "4 · SORTIE — voix et interface  ·  ANGLAIS",
      font=16, couleur=VERT[0])

box("d1", 210, 1390, 270, 105, "_on_delta(fragment)\nécran ET voix\nsimultanément", VERT)
box("d2", 530, 1390, 270, 105, "speak_stream_feed\ndécoupe par phrases\ncomplètes", VERT)
box("d3", 850, 1390, 200, 105, "File\nde phrases", VERT)
box("d4", 1100, 1390, 280, 105,
    "_stream_player (thread)\nclean_for_speech → cache\n→ Kokoro (af_heart, GPU)", VERT)
texte("n_d4", 1102, 1503, "espeak : un appel à la fois ; s'il plante, instance\nneuve. Parole coupée avant toute fermeture", couleur=ROUGE)
box("d5", 1430, 1390, 210, 105, "_play_samples\nsortie audio", VERT)
box("d6", 530, 1540, 310, 95, "ui_bridge → pywebview\nbulles, états, panneaux", VERT)

fleche("f_c8d1", "c8", "d1", cote="bas")
fleche("f_d1d2", "d1", "d2")
fleche("f_d2d3", "d2", "d3")
fleche("f_d3d4", "d3", "d4")
fleche("f_d4d5", "d4", "d5")
fleche("f_d1d6", "d1", "d6", cote="bas")

texte("n_d", 880, 1545,
      "Tu parles français, Nova répond en anglais : Kokoro n'a qu'UNE voix française\n"
      "sur 50. clean_for_speech (text_utils) injecte du vocabulaire juste avant la\n"
      "synthèse — c'est la couche qu'on oublie en traduisant outil par outil.\n"
      "\n"
      "La voix démarre à la 1re phrase pendant que le modèle génère encore la suite.\n"
      "Sans barge-in : micro muté. Avec barge-in : micro ouvert et surveillé —\n"
      "speaker.interrupt() coupe entre deux phrases.", font=12)

# Retour au tour suivant : marge droite (x=1725, entre les bandes et la colonne
# des threads), puis retour horizontal sur le flanc droit de _main_loop.
fleche_libre("f_retour", 1640, 1442,
             [[0, 0], [85, 0], [85, -1287], [-492, -1287]], couleur=MUET, style="dashed")
texte("n_retour", 1200, 130, "tour suivant : Nova se remet à l'écoute", font=12)

# ===========================================================================
# COLONNE DROITE — THREADS
# ===========================================================================
bande("bande_t", 1760, 230, 700, 655, GRIS[0])
texte("lbl_t", 1780, 242, "THREADS ET POINTS DE BASCULE", font=16, couleur=GRIS[0])

box("t0", 1790, 285, 640, 80,
    "Thread PRINCIPAL — fenêtre pywebview\nne jamais la déplacer dans un autre thread", GRIS)
box("t1", 1790, 385, 640, 80,
    "_main_loop — maître audio, un seul\nalterne veille et conversation", GRIS)
box("t2", 1790, 485, 640, 80,
    "Raccourcis clavier — keyboard.wait()\nafficher · réveiller · couper la parole", GRIS)
box("t3", 1790, 585, 640, 80,
    "Systray — pystray\nEmbeddings — chargés en fond au démarrage (~15 s)", GRIS)
box("t4", 1790, 685, 640, 80, "Proactivité — rappels d'agenda", GRIS)
box("t5", 1790, 785, 640, 80,
    "Moniteur barge-in — UN SEUL, UN PAR RÉPONSE\nFocus + Timbre (ta voix) → speaker.interrupt()", GRIS)

bande("bande_i", 1760, 925, 700, 490, ROUGE)
texte("lbl_i", 1780, 937, "INVARIANTS — ne pas casser", font=16, couleur=ROUGE)
texte(
    "inv", 1790, 975,
    "add_nvidia_dll_dirs() AVANT tout import de\n"
    "faster-whisper / torch — cause n°1 d'échec CUDA.\n"
    "\n"
    "Un seul InputStream, ouvert au démarrage et jamais\n"
    "refermé. Rouvrir le micro juste après sd.play()\n"
    "renvoie des buffers de zéros sous WASAPI.\n"
    "\n"
    "Le mute jette les chunks DANS le callback, à la\n"
    "source — sinon Nova s'entend parler et se réveille\n"
    "sur sa propre voix.\n"
    "\n"
    "_yield_request donne la priorité à l'écoute active.\n"
    "Sans lui : interblocage. Le moniteur barge-in garde\n"
    "le verrou jusqu'à la fin d'une réponse, laquelle\n"
    "attend une confirmation vocale qui veut ce verrou.\n"
    "\n"
    "Ollama renvoie HTTP 400 dès qu'il voit tool_calls\n"
    "dans l'historique. Réglé par _flatten_for_ollama,\n"
    "PAS en purgeant l'historique (ancien bug : Nova\n"
    "oubliait ses propres actions).\n"
    "\n"
    "Les observations d'outils partent en rôle system.\n"
    "En rôle assistant, les modèles locaux recopient la\n"
    "trace mot pour mot dans leur réponse.\n"
    "\n"
    "Chaque schéma d'outil coûte ~76 tokens ; le palier\n"
    "gratuit Groq plafonne à 8 000 tokens/minute.",
    font=12, couleur=NOIR)

# ===========================================================================
# VERIFICATION
# ===========================================================================
ids = [e["id"] for e in ELEMENTS]
erreurs = []

doublons = {i for i in ids if ids.count(i) > 1}
if doublons:
    erreurs.append(f"id en double : {doublons}")

seeds = [e["seed"] for e in ELEMENTS] + [e["versionNonce"] for e in ELEMENTS]
if len(seeds) != len(set(seeds)):
    erreurs.append("seed / versionNonce en double")

connus = set(ids)
for e in ELEMENTS:
    cid = e.get("containerId")
    if cid is not None:
        if cid not in connus:
            erreurs.append(f"{e['id']}: containerId '{cid}' inconnu")
        else:
            # la forme doit lister le texte en retour
            retour = [b["id"] for b in BY_ID[cid]["boundElements"]]
            if e["id"] not in retour:
                erreurs.append(f"{e['id']}: absent du boundElements de {cid}")
    for b in e.get("boundElements", []):
        if b["id"] not in connus:
            erreurs.append(f"{e['id']}: boundElements '{b['id']}' inconnu")
    for cle in ("startBinding", "endBinding"):
        bind = e.get(cle)
        if bind and bind["elementId"] not in connus:
            erreurs.append(f"{e['id']}: {cle} '{bind['elementId']}' inconnu")
    if e["type"] == "arrow":
        if e["points"][0] != [0, 0]:
            erreurs.append(f"{e['id']}: le premier point n'est pas [0, 0]")

doc = {
    "type": "excalidraw", "version": 2, "source": "https://excalidraw.com",
    "elements": ELEMENTS,
    "appState": {"gridSize": 20, "gridStep": 5, "gridModeEnabled": False,
                 "viewBackgroundColor": "#ffffff"},
    "files": {},
}

# Par defaut : le .excalidraw voisin de ce script.
sortie = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "nova-architecture.excalidraw")
with open(sortie, "w", encoding="utf-8", newline="\n") as f:
    json.dump(doc, f, ensure_ascii=False, indent=2)

# Relecture : le JSON doit se recharger tel quel.
with open(sortie, encoding="utf-8") as f:
    relu = json.load(f)

print(f"{len(ELEMENTS)} éléments écrits dans {sortie}")
par_type = {}
for e in ELEMENTS:
    par_type[e["type"]] = par_type.get(e["type"], 0) + 1
print("  répartition :", par_type)
print(f"  relecture JSON : {len(relu['elements'])} éléments — OK")
if erreurs:
    print("\nERREURS :")
    for x in erreurs:
        print("  -", x)
    sys.exit(1)
print("  vérifications : ids uniques, seeds uniques, liaisons cohérentes — OK")
