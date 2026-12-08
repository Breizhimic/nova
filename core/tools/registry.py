"""
Registre des outils : agrege TOUS les outils (built-in + plugins) via le systeme
de plugins, et expose l'API attendue par le cerveau (brain.py) :

  - TOOL_SCHEMAS                       : liste des schemas pour le LLM
  - is_destructive(name, args)         : faut-il une confirmation vocale ?
  - execute_tool(name, args, vision)   : execute l'outil, renvoie une phrase

Depuis la migration vers les plugins, il n'y a PLUS de logique d'outil ici :
chaque outil vit dans un fichier de core/tools/plugins/ (les outils "built-in"
dans plugins/builtins.py, qui s'appuie sur core/tools/_builtin_impl.py).
Ajouter un outil = deposer un fichier dans plugins/ (voir plugins/README.md),
sans jamais modifier ce fichier.
"""

import logging

from core.tools import plugin_loader

log = logging.getLogger(__name__)

TOOL_SCHEMAS = []          # schemas pour le LLM (rempli au chargement)
_HANDLERS = {}             # name -> run(args, ctx)
_DESTRUCTIVE = {}          # name -> bool | callable(args) -> bool


def is_destructive(name: str, args: dict) -> bool:
    """Indique si l'outil demande une confirmation vocale pour ces arguments."""
    rule = _DESTRUCTIVE.get(name, False)
    try:
        return rule(args or {}) if callable(rule) else bool(rule)
    except Exception:
        return False


def execute_tool(name: str, args: dict, vision_cfg: dict = None) -> str:
    """Route vers l'outil demande et renvoie sa reponse (phrase en francais)."""
    if args is None:
        args = {}
    fn = _HANDLERS.get(name)
    if fn is None:
        return f"Outil inconnu : {name}"
    try:
        return fn(args, {"vision_cfg": vision_cfg or {}})
    except Exception as e:
        return f"Error while running {name}: {e}"


def _load_tools():
    """Decouvre tous les plugins et construit schemas / routage / confirmations."""
    for t in plugin_loader.load_plugins():
        if t.name in _HANDLERS:
            log.warning("[TOOLS] Outil '%s' en double : ignore.", t.name)
            continue
        _HANDLERS[t.name] = t.run
        _DESTRUCTIVE[t.name] = t.destructive
        TOOL_SCHEMAS.append(t.schema)
    log.info("[TOOLS] %d outils charges.", len(TOOL_SCHEMAS))


_load_tools()
