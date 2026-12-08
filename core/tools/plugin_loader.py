"""
Chargeur de plugins.

Decouvre et importe automatiquement chaque module de core/tools/plugins/,
et renvoie la liste agregee de leurs objets Tool. Robuste : un plugin qui echoue
a l'import est signale (log) mais ne bloque PAS le chargement des autres.
"""

import importlib
import pkgutil
import logging

log = logging.getLogger(__name__)


def load_plugins(package: str = "core.tools.plugins") -> list:
    """Renvoie la liste des Tool fournis par tous les plugins du package."""
    tools = []
    try:
        pkg = importlib.import_module(package)
    except Exception as e:
        log.warning("[PLUGINS] Package de plugins introuvable (%s) : %s", package, e)
        return tools

    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_"):
            continue  # modules prives / utilitaires
        try:
            mod = importlib.import_module(f"{package}.{info.name}")
        except Exception as e:
            log.warning("[PLUGINS] Echec import du plugin '%s' : %s", info.name, e)
            continue
        mod_tools = getattr(mod, "TOOLS", None)
        if not mod_tools:
            log.warning("[PLUGINS] Le plugin '%s' n'expose pas de liste TOOLS, ignore.",
                        info.name)
            continue
        tools.extend(mod_tools)
        log.info("[PLUGINS] Plugin '%s' charge (%d outil(s)).", info.name, len(mod_tools))
    return tools
