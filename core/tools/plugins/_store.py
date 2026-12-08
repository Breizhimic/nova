"""Stockage JSON partagé pour les plugins (agenda, contacts, préférences...).

Fichiers dans <Documents>/Notes Nova/. Le nom commence par « _ » -> ignoré par
le chargeur de plugins (ce n'est pas un plugin, juste un utilitaire).
"""

import os
import json


def _dir():
    for d in (os.path.expanduser("~/OneDrive/Documents"), os.path.expanduser("~/Documents")):
        if os.path.isdir(d):
            base = d
            break
    else:
        base = os.path.expanduser("~")
    folder = os.path.join(base, "Notes Nova")
    os.makedirs(folder, exist_ok=True)
    return folder


def load(name, default):
    try:
        with open(os.path.join(_dir(), name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, data):
    try:
        with open(os.path.join(_dir(), name), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False
