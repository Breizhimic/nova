"""
Outil : presse-papier Windows (lire / ecrire).

Implementation sans dependance supplementaire : on passe par PowerShell
(Get-Clipboard / Set-Clipboard), toujours present sous Windows.
"""

import subprocess


def read_clipboard() -> str:
    """Renvoie le contenu texte du presse-papier."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True, text=True, timeout=6,
        )
        txt = (r.stdout or "").strip()
        if not txt:
            return "The clipboard is empty, or holds something that isn't text."
        # Tronque si vraiment long (reponse orale)
        if len(txt) > 2000:
            txt = txt[:2000] + " …"
        return f"The clipboard contains: {txt}"
    except Exception as e:
        return f"Clipboard read error: {e}"


def write_clipboard(text: str) -> str:
    """Place un texte dans le presse-papier."""
    if not text:
        return "Nothing to copy."
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
            input=text, text=True, timeout=6,
        )
        return "Copied to the clipboard."
    except Exception as e:
        return f"Clipboard copy error: {e}"
