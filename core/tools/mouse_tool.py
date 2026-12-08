"""
Outil : controle de la souris.

NOTE IMPORTANTE : le clic se fait a des COORDONNEES (x, y) en pixels.
Cliquer "sur un lien web" precisement necessite la vision (voir screen.py)
pour d'abord trouver ou se trouve l'element. Ici on fournit les briques de base.
"""

import pyautogui

pyautogui.FAILSAFE = True


def screen_size() -> str:
    w, h = pyautogui.size()
    return f"Screen resolution: {w} by {h}."


def move_to(x: int, y: int) -> str:
    try:
        pyautogui.moveTo(int(x), int(y), duration=0.3)
        return f"Mouse moved to {x}, {y}."
    except Exception as e:
        return f"Move error: {e}"


def click(x: int = None, y: int = None, button: str = "left") -> str:
    try:
        if x is not None and y is not None:
            pyautogui.click(int(x), int(y), button=button)
            return f"Clic {button} en ({x}, {y})."
        pyautogui.click(button=button)
        return f"Clic {button} a la position actuelle."
    except Exception as e:
        return f"Click error: {e}"


def double_click(x: int = None, y: int = None) -> str:
    try:
        if x is not None and y is not None:
            pyautogui.doubleClick(int(x), int(y))
            return f"Double-clic en ({x}, {y})."
        pyautogui.doubleClick()
        return "Double-clicked."
    except Exception as e:
        return f"Double-click error: {e}"


def scroll(amount: int) -> str:
    """amount > 0 : monte ; amount < 0 : descend."""
    try:
        pyautogui.scroll(int(amount))
        return f"Scrolled {amount}."
    except Exception as e:
        return f"Scroll error: {e}"
