"""
Configuration centralisee du logging pour Nova.

Pourquoi le logging plutot que des print() :
  - NIVEAUX : chaque message a une importance (DEBUG / INFO / WARNING / ERROR).
    On peut afficher tout en debug et seulement les problemes en production,
    SANS toucher au code.
  - HORODATAGE + MODULE : chaque ligne indique l'heure et d'ou elle vient
    ([nova.brain], [nova.listener]...), ce qui rend le diagnostic bien plus rapide.
  - REDIRECTION : on peut envoyer les logs dans un FICHIER (utile quand Nova
    tourne en arriere-plan via pythonw, sans console) en plus (ou au lieu) de
    la console, d'une seule ligne ici.
  - CONTROLE GLOBAL : couper ou augmenter la verbosite se fait a un seul endroit.

Usage :
    from core.logging_setup import setup_logging
    setup_logging()                      # une fois, au demarrage (agent.py)
    import logging
    log = logging.getLogger(__name__)    # dans chaque module
    log.info("message")
"""

import logging
import sys


def setup_logging(level=logging.INFO, logfile=None):
    """Configure le logger racine (idempotent : ne s'installe qu'une fois).

    level   : niveau minimum affiche (logging.INFO par defaut).
    logfile : chemin optionnel d'un fichier de log (en plus de la console).
    """
    root = logging.getLogger()
    if getattr(root, "_nova_configured", False):
        return  # deja configure : on ne rajoute pas de handlers en double
    root.setLevel(level)

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s",
                            datefmt="%H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    root.addHandler(console)

    if logfile:
        try:
            from logging.handlers import RotatingFileHandler
            # Rotation : 1 Mo par fichier, 3 archives -> le log ne grossit pas sans fin.
            fh = RotatingFileHandler(logfile, maxBytes=1_000_000, backupCount=3,
                                     encoding="utf-8")
            fh.setFormatter(fmt)
            root.addHandler(fh)
        except Exception as e:  # un souci de fichier ne doit jamais bloquer Nova
            root.warning("Impossible d'ouvrir le fichier de log %s : %s", logfile, e)

    root._nova_configured = True
