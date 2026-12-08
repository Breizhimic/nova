"""
Chargement de la configuration depuis config.yaml.

Le fichier est cherche a la RACINE du projet (a cote de agent.py), puis dans
le dossier core/ en repli. Le chemin reellement charge est affiche au demarrage
pour eviter toute ambiguite quand plusieurs copies coexistent.
"""

import os
import yaml

_CORE_DIR = os.path.dirname(__file__)
_ROOT_DIR = os.path.dirname(_CORE_DIR)

# Emplacements possibles, par ordre de priorite (racine d'abord).
_CANDIDATES = [
    os.path.join(_ROOT_DIR, "config.yaml"),   # <racine>/config.yaml  (canonique)
    os.path.join(_CORE_DIR, "config.yaml"),   # <racine>/core/config.yaml (repli)
]


import logging

log = logging.getLogger(__name__)


# Modele de vision Groq utilise quand llm.groq_vision_model n'est pas renseigne.
# DEFINI ICI ET NULLE PART AILLEURS : brain.py et core/tools/screen.py l'importent.
# Avant, chacun avait sa propre valeur en dur (meta-llama/llama-4-scout-...), un
# modele retire par Groq : des que la cle de config manquait, la vision partait
# silencieusement sur un modele mort (HTTP 404).
# Octobre 2026 : qwen/qwen3.6-27b a disparu a son tour (404) ; qwen3.8-27b
# lit bien les images (verifie en direct).
DEFAULT_GROQ_VISION_MODEL = "qwen/qwen3.8-27b"


# Overrides ecrits par le panneau de reglages de l'interface. On NE modifie
# JAMAIS config.yaml (pour preserver tes commentaires) : les reglages changes
# depuis l'UI vont dans ce petit fichier, fusionne par-dessus config.yaml.
_LOCAL_PATH = os.path.join(_ROOT_DIR, "config_local.yaml")


def _deep_merge(base, over):
    """Fusionne recursivement 'over' dans 'base' (dicts). 'over' est prioritaire."""
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def load_config(path=None):
    """Charge et renvoie le dictionnaire de configuration (config.yaml + overrides)."""
    if path is None:
        path = next((p for p in _CANDIDATES if os.path.exists(p)), _CANDIDATES[0])
    log.info(f"[CONFIG] Fichier charge : {path}")
    # Avertit si une 2e copie existe ailleurs (source classique de confusion)
    others = [p for p in _CANDIDATES if p != path and os.path.exists(p)]
    if others:
        log.info(f"[CONFIG] ATTENTION : une autre copie existe et est IGNOREE -> {others[0]}")
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    # Applique les overrides de l'UI par-dessus
    if os.path.exists(_LOCAL_PATH):
        try:
            with open(_LOCAL_PATH, "r", encoding="utf-8") as f:
                local = yaml.safe_load(f) or {}
            _deep_merge(cfg, local)
            log.info(f"[CONFIG] Overrides appliques depuis {_LOCAL_PATH}")
        except Exception as e:
            log.info(f"[CONFIG] Overrides ignores ({e})")
    return cfg


def save_overrides(updates: dict):
    """Fusionne 'updates' (dict imbrique) dans config_local.yaml, sans toucher a
    config.yaml. Renvoie True si l'ecriture a reussi."""
    try:
        existing = {}
        if os.path.exists(_LOCAL_PATH):
            with open(_LOCAL_PATH, "r", encoding="utf-8") as f:
                existing = yaml.safe_load(f) or {}
        _deep_merge(existing, updates or {})
        with open(_LOCAL_PATH, "w", encoding="utf-8") as f:
            f.write("# Reglages modifies depuis l'interface Nova (fusionnes sur config.yaml).\n")
            f.write("# Tu peux editer ou supprimer ce fichier ; config.yaml reste la reference.\n")
            yaml.safe_dump(existing, f, allow_unicode=True, sort_keys=False)
        return True
    except Exception as e:
        log.info(f"[CONFIG] Echec ecriture overrides : {e}")
        return False