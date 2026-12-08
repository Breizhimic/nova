"""
Outil : memoire LONG TERME persistee sur disque.

Contrairement a la memoire de conversation (dans brain.py, qui s'efface a la
fermeture), ces faits/preferences sont ecrits dans un fichier JSON et survivent
d'une session a l'autre. Au demarrage, brain.py les injecte dans le contexte
pour que Nova s'en souvienne naturellement.

Fichier : <Documents>/Notes Nova/nova_memoire.json
"""

import os
import json

_FILENAME = "nova_memoire.json"


def _memory_path():
    """Chemin du fichier memoire (cree le dossier au besoin)."""
    candidates = [
        os.path.expanduser("~/OneDrive/Documents"),
        os.path.expanduser("~/Documents"),
    ]
    base = next((d for d in candidates if os.path.isdir(d)), os.path.expanduser("~"))
    folder = os.path.join(base, "Notes Nova")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, _FILENAME)


def _load():
    try:
        with open(_memory_path(), encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("faits"), list):
                return data
    except Exception:
        pass
    return {"faits": []}


def _save(data):
    with open(_memory_path(), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def remember(content: str) -> str:
    """Memorise durablement un fait ou une preference."""
    content = (content or "").strip()
    if not content:
        return "There's nothing to remember."
    data = _load()
    faits = data.setdefault("faits", [])
    if content.lower() in (f.lower() for f in faits):
        return "I already knew that."
    faits.append(content)
    try:
        _save(data)
    except Exception as e:
        return f"I couldn't save that: {e}"
    return "Noted, I'll remember that."


def recall(query: str = "") -> str:
    """Renvoie les faits memorises, filtres par query si fournie."""
    faits = _load().get("faits", [])
    if not faits:
        return "I haven't remembered anything about you yet."
    q = (query or "").strip().lower()
    if q:
        hits = [f for f in faits if q in f.lower()]
        if hits:
            faits = hits
    return "Here's what I remember: " + " ; ".join(faits) + "."


def forget(query: str) -> str:
    """Oublie les faits contenant query."""
    q = (query or "").strip().lower()
    if not q:
        return "Que dois-je oublier exactement ?"
    data = _load()
    faits = data.get("faits", [])
    kept = [f for f in faits if q not in f.lower()]
    removed = len(faits) - len(kept)
    data["faits"] = kept
    try:
        _save(data)
    except Exception as e:
        return f"I couldn't update my memory: {e}"
    return f"Forgot {removed} item(s)." if removed else "I found nothing to forget about that."


def load_facts_text() -> str:
    """Texte des faits memorises (pour injection dans le prompt systeme). '' si vide."""
    faits = _load().get("faits", [])
    return "\n".join(f"- {f}" for f in faits) if faits else ""
