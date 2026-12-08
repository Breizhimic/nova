"""
Routeur d'intention LOCAL : court-circuite les demandes triviales (heure, volume,
media, etat systeme, taches) pour y repondre SANS appel au LLM.

Avantages : reponse quasi instantanee et zero token consomme sur ces cas ultra
frequents. On reste CONSERVATEUR : au moindre doute, route() renvoie None et la
demande part normalement vers le cerveau (brain.chat).
"""

import re


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower().strip())


def route(text: str):
    """Renvoie une reponse (str) a dire directement, ou None si a confier au LLM."""
    t = _norm(text)
    if not t:
        return None

    # Imports locaux (evite tout couplage a l'import du module)
    from core.tools import registry, media_tool, system_tool, todo_tool

    # --- Heure / date ---
    if (re.search(r"\bquelle heure\b", t) or "il est quelle heure" in t
            or re.search(r"\bl'heure\b", t)):
        return registry.execute_tool("get_datetime", {})
    if (re.search(r"\bquel jour\b", t) or "on est quel jour" in t
            or re.search(r"\bquelle date\b", t) or "quelle est la date" in t
            or "on est le combien" in t):
        return registry.execute_tool("get_datetime", {})

    # --- Volume ---
    if re.search(r"\b(monte|augmente|hausse)\b.*\b(son|volume)\b", t) or "plus fort" in t:
        return media_tool.set_volume("up")
    if re.search(r"\b(baisse|r[ée]duis|diminue)\b.*\b(son|volume)\b", t) or "moins fort" in t:
        return media_tool.set_volume("down")
    if re.search(r"\bcoupe\b.*\bson\b", t) or "en sourdine" in t or "mets muet" in t:
        return media_tool.set_volume("mute")

    # --- Media ---
    if t in ("pause", "mets pause") or "mets en pause" in t or "sur pause" in t:
        return media_tool.media_control("play_pause")
    if (re.search(r"\b(chanson|musique|piste|titre|morceau)\s+suivante?\b", t)
            or "passe à la suivante" in t or "passe la suivante" in t
            or "chanson d'après" in t):
        return media_tool.media_control("next")
    if re.search(r"\b(chanson|musique|piste|titre|morceau)\s+pr[ée]c[ée]dente?\b", t):
        return media_tool.media_control("previous")

    # --- Etat systeme ---
    if ("combien de batterie" in t or "état du système" in t or "etat du systeme" in t
            or re.search(r"\bniveau de batterie\b", t)):
        return system_tool.system_status()

    # --- Taches ---
    if ("ma liste de tâches" in t or "ma liste de taches" in t
            or "qu'est-ce que j'ai à faire" in t or "qu'ai-je à faire" in t):
        return todo_tool.list_todos()

    return None
