"""
Outil : taper du texte au clavier (dictee).

Utilise pyautogui pour simuler la frappe dans l'application active.
Un petit delai laisse le temps de cliquer dans le bon champ si besoin.
"""

import time
import pyautogui

# Securite pyautogui : coin haut-gauche de l'ecran = arret d'urgence
pyautogui.FAILSAFE = True


def type_text(text: str, delay_before: float = 0.5) -> str:
    """Tape le texte donne dans la fenetre active."""
    if not text:
        return "Nothing to type."
    time.sleep(delay_before)
    try:
        # interval donne un rythme de frappe naturel et fiable
        pyautogui.write(text, interval=0.01)
        return f"Typed the text ({len(text)} characters)."
    except Exception as e:
        return f"Typing error: {e}"


def press_key(key: str) -> str:
    """Appuie sur une touche speciale (enter, tab, esc, etc.) ou un raccourci 'ctrl+s'."""
    if not key:
        return "No key given."
    try:
        if "+" in key:
            parts = [k.strip() for k in key.split("+")]
            pyautogui.hotkey(*parts)
        else:
            pyautogui.press(key.strip())
        return f"Key '{key}' sent."
    except Exception as e:
        return f"Key '{key}' error: {e}"
