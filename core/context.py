"""
Conscience du contexte : décrit brièvement ce que fait l'utilisateur MAINTENANT
(fenêtre / application active), pour que Nova adapte ses actions.

Utilisé par brain.py (injecté comme note système avant chaque requête LLM).
Import de pygetwindow paresseux ; renvoie '' si indisponible (jamais d'erreur).
"""


def active_context() -> str:
    """Courte phrase sur la fenêtre active, ou '' si on ne peut pas la lire."""
    try:
        import pygetwindow as gw
        win = gw.getActiveWindow()
        title = (win.title if win else "") or ""
        title = title.strip()
        if title:
            return f"la fenêtre active est « {title[:90]} »."
    except Exception:
        pass
    return ""
