"""
Outil : controle media (lecture/pause/piste) et volume systeme.

Utilise les TOUCHES MEDIA virtuelles de Windows via pyautogui. Elles agissent
sur l'application media active (Spotify, YouTube dans le navigateur, VLC...),
exactement comme les touches media d'un clavier.
"""

import pyautogui

pyautogui.FAILSAFE = True

# Synonymes parles -> touche media
_MEDIA_KEYS = {
    "play_pause": "playpause", "play": "playpause", "pause": "playpause",
    "lecture": "playpause", "reprendre": "playpause",
    "next": "nexttrack", "suivant": "nexttrack", "suivante": "nexttrack",
    "previous": "prevtrack", "precedent": "prevtrack", "precedente": "prevtrack",
    "stop": "stop", "arret": "stop",
}


def media_control(action: str) -> str:
    """Envoie une commande media (play/pause, piste suivante/precedente, stop)."""
    key = _MEDIA_KEYS.get((action or "").strip().lower())
    if not key:
        return f"Unknown media command: {action}."
    try:
        pyautogui.press(key)
        libelle = {"playpause": "Lecture/pause", "nexttrack": "Piste suivante",
                   "prevtrack": "Previous track", "stop": "Stopped"}[key]
        return f"{libelle}."
    except Exception as e:
        return f"Media command error: {e}"


def set_volume(action: str, steps: int = 5) -> str:
    """Monte/baisse/coupe le volume systeme.
    steps = nombre de crans (1 cran ~ 2%). Ignore pour 'mute'."""
    a = (action or "").strip().lower()
    try:
        if a in ("mute", "muet", "couper", "silence"):
            pyautogui.press("volumemute")
            return "Sound muted, or unmuted."
        if a in ("up", "monter", "plus", "augmenter", "hausser"):
            key = "volumeup"
        elif a in ("down", "baisser", "moins", "reduire", "diminuer"):
            key = "volumedown"
        else:
            return f"Action volume inconnue : {action}."
        n = max(1, min(int(steps or 5), 20))
        for _ in range(n):
            pyautogui.press(key)
        return "Volume up." if key == "volumeup" else "Volume down."
    except Exception as e:
        return f"Volume error: {e}"
