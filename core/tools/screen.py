"""
Outil : capture et analyse de l'ecran (vision).

1. screenshot()       -> capture l'ecran dans un fichier PNG temporaire
2. analyze_screen()   -> envoie l'image a un modele de vision (LLM multimodal)
                         et renvoie une description / reponse a une question

Pour la vision en local, on utilise Ollama avec un modele multimodal
(ex: qwen2.5vl ou llava). Si indisponible, on bascule sur Groq vision.
"""

import os
import time
import base64
import tempfile
import requests

import pyautogui

from core.config import DEFAULT_GROQ_VISION_MODEL

# Consigne ajoutee a chaque question pour une reponse orale courte et sans raisonnement
_VISION_INSTRUCTION = (
    " Answer in 2 or 3 sentences at most, spoken style, in English, "
    "no reasoning, no bullet lists, no tags."
)


import logging

log = logging.getLogger(__name__)


def _clean_vision_output(text: str) -> str:
    """Nettoie la sortie vision pour la lecture vocale et l'affichage.
    - retire les blocs de raisonnement <think>...</think>
    - retire les phrases de raisonnement en texte brut (modeles qui "pensent a voix haute")
    - retire le markdown lourd (puces, gras)
    - condense en un paragraphe lisible
    """
    import re
    if not text:
        return ""
    # Supprime les blocs de raisonnement balises
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"</?think>", "", text, flags=re.IGNORECASE)
    # Retire les lignes de raisonnement en texte brut (souvent en anglais, meta)
    # Jamais une tournure qui DECRIT (« The image is... », « Looking at... ») :
    # depuis que la vision repond en anglais, ces marqueurs effacaient la reponse.
    reasoning_markers = (
        "the user wants", "the user is asking", "i need to", "i should",
        "let's", "let me", "wait,", "actually,", "re-evaluate",
        "analyze the", "1. analyze", "i must", "synthesize", "without reasoning",
    )
    kept = []
    for line in text.split("\n"):
        low = line.strip().lower()
        if any(low.startswith(m) or m in low[:40] for m in reasoning_markers):
            continue
        kept.append(line)
    # Tout serait retire : le filtre se trompe, mieux vaut la reponse brute que rien.
    text = "\n".join(kept) if "".join(kept).strip() else text
    # Retire puces et gras markdown
    text = re.sub(r"^[\s>*\-•]+", "", text, flags=re.MULTILINE)
    text = text.replace("**", "").replace("*", "").replace("`", "")
    # Condense les espaces/sauts de ligne multiples
    text = re.sub(r"\n{2,}", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = text.strip()
    # Si apres nettoyage il ne reste rien d'utile, message honnete
    if len(text) < 3:
        return "I couldn't describe the screen clearly."
    return text


def _active_window_region():
    """Renvoie (left, top, width, height) de la fenetre au premier plan,
    ou None si indisponible. Sert a ne capturer que la fenetre active plutot
    que tout l'ecran (reponses vision plus precises + images plus legeres)."""
    try:
        import pygetwindow as gw
        win = gw.getActiveWindow()
        if win is None:
            return None
        left, top, width, height = win.left, win.top, win.width, win.height
        if width <= 0 or height <= 0:
            return None  # fenetre minimisee/invalide -> repli plein ecran
        # Recadre dans les limites de l'ecran (coordonnees negatives possibles)
        screen_w, screen_h = pyautogui.size()
        left, top = max(0, left), max(0, top)
        width = min(width, screen_w - left)
        height = min(height, screen_h - top)
        if width <= 0 or height <= 0:
            return None
        return (left, top, width, height)
    except Exception:
        return None


def take_screenshot(path: str = None, active_window_only: bool = True) -> str:
    """Capture l'ecran et renvoie le chemin du PNG.

    Par defaut, ne capture que la FENETRE ACTIVE (plus pertinent pour la vision).
    Repli automatique sur l'ecran entier si la fenetre active est introuvable."""
    if path is None:
        path = os.path.join(tempfile.gettempdir(), f"agent_screen_{int(time.time())}.png")
    region = _active_window_region() if active_window_only else None
    try:
        img = pyautogui.screenshot(region=region) if region else pyautogui.screenshot()
    except Exception:
        img = pyautogui.screenshot()   # repli robuste plein ecran
    img.save(path)
    return path


def _encode_image(path: str) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def read_screen_text(copy: bool = False) -> str:
    """Lit le texte de la FENETRE ACTIVE par OCR (fiable, sans modele de vision).
    Si copy=True, place aussi le texte dans le presse-papier."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return ("OCR isn't installed "
                "(pip install pytesseract, plus the Tesseract engine).")
    # Auto-localisation de Tesseract (evite d'avoir a configurer le PATH Windows)
    if os.name == "nt":
        for _cand in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                      r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
            if os.path.isfile(_cand):
                pytesseract.pytesseract.tesseract_cmd = _cand
                break
    path = take_screenshot()  # fenetre active par defaut
    try:
        txt = pytesseract.image_to_string(Image.open(path), lang="fra")
    except Exception as e:
        return f"OCR error: {e}. Is the Tesseract engine installed?"

    import re as _re
    txt = _re.sub(r"[ \t]+", " ", txt)
    txt = _re.sub(r"\n{2,}", "\n", txt).strip()
    if not txt:
        return "I couldn't read any text on screen."

    if copy:
        try:
            from core.tools import clipboard_tool
            clipboard_tool.write_clipboard(txt)
        except Exception:
            pass
        prefixe = "(text copied to the clipboard) "
    else:
        prefixe = ""
    return (f"{prefixe}Texte lu a l'ecran (a restituer ou resumer a l'oral selon la "
            f"demande) :\n{txt[:4000]}")


def analyze_screen(question: str, vision_cfg: dict) -> str:
    """
    Capture l'ecran et pose une question a un modele de vision.
    vision_cfg = {ollama_url, ollama_vision_model, groq_api_key, groq_vision_model}
    """
    path = take_screenshot()
    img_b64 = _encode_image(path)
    prompt = (question or "Describe what you see on screen.") + _VISION_INSTRUCTION

    # Essai 1 : Ollama vision (local) - saute si skip_ollama (mode groq pur)
    if not vision_cfg.get("skip_ollama", False):
        ollama_url   = vision_cfg.get("ollama_url", "http://localhost:11434")
        vision_model = vision_cfg.get("ollama_vision_model", "qwen2.5vl:7b")
        try:
            r = requests.post(
                f"{ollama_url}/api/chat",
                json={
                    "model": vision_model,
                    "messages": [{
                        "role": "user",
                        "content": prompt,
                        "images": [img_b64],
                    }],
                    "stream": False,
                },
                timeout=20,
            )
            if r.status_code == 200:
                return _clean_vision_output(r.json()["message"]["content"].strip())
        except Exception as e:
            log.info(f"[VISION] Ollama vision indisponible : {e}")

    # Essai 2 : Groq vision (fallback)
    groq_key   = vision_cfg.get("groq_api_key", "")
    groq_model = vision_cfg.get("groq_vision_model") or DEFAULT_GROQ_VISION_MODEL
    if groq_key:
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}"},
                json={
                    "model": groq_model,
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url",
                             "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                        ],
                    }],
                    "reasoning_effort": "none",   # coupe le "raisonnement" (fini le pave anglais)
                    "temperature": 0.3,
                    "max_completion_tokens": 300,
                },
                timeout=30,
            )
            if r.status_code == 200:
                return _clean_vision_output(r.json()["choices"][0]["message"]["content"].strip())
            elif r.status_code == 404:
                log.info(f"[VISION] HTTP 404 : modele vision introuvable ({r.text[:150]})")
                return ("I can't analyse the screen: the vision model "
                        "is gone. It needs updating in the configuration.")
            else:
                log.info(f"[VISION] Groq HTTP {r.status_code} : {r.text[:150]}")
                return "I can't analyse the screen right now."
        except Exception as e:
            log.info(f"[VISION] erreur : {e}")
            return "I can't analyse the screen right now."

    return "No vision model available: neither Ollama vision nor a Groq key."