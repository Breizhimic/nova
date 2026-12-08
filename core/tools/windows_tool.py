"""
Outil : gestion des fenetres et applications par leur NOM.

Contrairement a alt+f4 (qui ferme la fenetre active, pas forcement la bonne),
ces fonctions ciblent une application precise par son nom, peu importe
quelle fenetre est au premier plan.

Utilise psutil (processus) + pygetwindow (fenetres).
"""

import subprocess

# Les noms de processus vivent dans le registre d'apps UNIQUE (partage avec apps.py).
# process_names(nom) renvoie la liste de .exe a cibler, avec repli si l'app est inconnue.
from core.tools.app_registry import process_names as _resolve_process_names


def close_app(app_name: str) -> str:
    """Ferme TOUTES les fenetres/processus d'une application par son nom."""
    if not app_name:
        return "No application specified."

    proc_names = _resolve_process_names(app_name)

    try:
        import psutil
    except ImportError:
        return "psutil isn't installed, so I can't close by name."

    killed = 0
    target_lower = [p.lower() for p in proc_names]
    for proc in psutil.process_iter(["name"]):
        try:
            pname = (proc.info["name"] or "").lower()
            if pname in target_lower:
                proc.terminate()   # fermeture propre (pas kill brutal)
                killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if killed > 0:
        return f"Closed {app_name} ({killed} processes)."
    return f"I couldn't find {app_name} running."


def list_open_apps() -> str:
    """Liste les applications avec une fenetre visible (pour info/debug)."""
    try:
        import pygetwindow as gw
    except ImportError:
        return "pygetwindow isn't installed."
    titles = [t for t in gw.getAllTitles() if t.strip()]
    if not titles:
        return "No visible windows."
    return "Open windows: " + ", ".join(titles[:15])


def _find_window(name: str):
    """Trouve la 1re fenetre dont le titre contient name (insensible a la casse)."""
    import pygetwindow as gw
    key = (name or "").strip().lower()
    for w in gw.getAllWindows():
        title = (w.title or "").strip()
        if title and key in title.lower():
            return w
    return None


def manage_window(action: str, name: str) -> str:
    """Cible une fenetre par son nom et la met au premier plan / la reduit / l'agrandit.
    action : 'focus' (premier plan) | 'minimize' (reduire) | 'maximize' (agrandir)."""
    if not name:
        return "Which window?"
    try:
        import pygetwindow  # noqa: F401  (verifie la dispo)
    except ImportError:
        return "pygetwindow isn't installed, so I can't manage windows."

    win = _find_window(name)
    if win is None:
        return f"I can't find a window named '{name}'."

    a = (action or "").strip().lower()
    try:
        if a in ("focus", "premier plan", "avant", "activer", "afficher"):
            try:
                win.restore()   # sort d'un etat minimise avant d'activer
            except Exception:
                pass
            win.activate()
            return f"Brought '{win.title}' to the front."
        if a in ("minimize", "reduire", "minimiser"):
            win.minimize()
            return f"Minimised '{win.title}'."
        if a in ("maximize", "agrandir", "maximiser", "plein ecran"):
            win.maximize()
            return f"Maximised '{win.title}'."
        return f"Unknown window action: {action}."
    except Exception as e:
        return f"I couldn't {action} the window: {e}"
