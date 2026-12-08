"""
Outils : energie (verrouiller / veille / eteindre / redemarrer) et luminosite ecran.

Les actions eteindre/redemarrer/veille passent par la confirmation vocale
(voir is_destructive dans registry.py). Verrouiller est sans risque.
"""

import subprocess

_POWER = {
    "lock": ("rundll32.exe user32.dll,LockWorkStation", "Locked."),
    "verrouiller": ("rundll32.exe user32.dll,LockWorkStation", "Locked."),
    "sleep": ("rundll32.exe powrprof.dll,SetSuspendState 0,1,0", "Mise en veille."),
    "veille": ("rundll32.exe powrprof.dll,SetSuspendState 0,1,0", "Mise en veille."),
    "shutdown": ("shutdown /s /t 0", "Extinction en cours."),
    "eteindre": ("shutdown /s /t 0", "Extinction en cours."),
    "restart": ("shutdown /r /t 0", "Restarting now."),
    "redemarrer": ("shutdown /r /t 0", "Restarting now."),
}


def power_action(action: str) -> str:
    """Verrouille / met en veille / eteint / redemarre le PC."""
    entry = _POWER.get((action or "").strip().lower())
    if not entry:
        return f"Action d'alimentation inconnue : {action}."
    cmd, msg = entry
    try:
        subprocess.Popen(cmd, shell=True)
        return msg
    except Exception as e:
        return f"Error: {e}"


def screen_brightness(level=None, action: str = "") -> str:
    """Regle la luminosite de l'ecran.
    level : pourcentage cible 0-100. action : 'up'/'down' pour ajuster par pas."""
    try:
        import screen_brightness_control as sbc
    except ImportError:
        return ("Brightness control isn't installed "
                "(pip install screen-brightness-control).")
    try:
        if action:
            a = action.strip().lower()
            cur = sbc.get_brightness()
            cur = cur[0] if isinstance(cur, list) else cur
            if a in ("up", "monter", "plus", "augmenter"):
                target = min(100, int(cur) + 15)
            elif a in ("down", "baisser", "moins", "reduire", "diminuer"):
                target = max(0, int(cur) - 15)
            else:
                return f"Unknown brightness action: {action}."
        elif level is not None:
            target = max(0, min(100, int(level)))
        else:
            return "Give me a level from 0 to 100, or say up or down."
        sbc.set_brightness(target)
        return f"Brightness set to {target} percent."
    except Exception as e:
        return f"Brightness error: {e}"
