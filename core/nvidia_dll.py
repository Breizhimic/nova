"""
Injection des dossiers de DLL NVIDIA (cuBLAS, cuDNN, cuda_runtime) dans le chemin
de recherche des DLL de Windows.

faster-whisper (via ctranslate2) a besoin de ces DLL, installees par pip
(nvidia-cublas-cu12, nvidia-cudnn-cu12...). Il faut ajouter leurs dossiers AVANT
d'importer faster_whisper, sinon le chargement echoue (cause n°1 d'echec sous Windows).

Ce module centralise la logique, auparavant dupliquee dans agent.py et transcriber.py.
Il n'importe RIEN de lourd (ni torch, ni whisper) : on peut donc l'appeler tres tot,
y compris avant l'import de F5-TTS/torch, sans casser l'ordre de chargement.

Note : `nvidia` est un paquet "namespace" dont __file__ vaut None ; on passe donc
par chaque sous-paquet pour recuperer son chemin physique.
"""

import os
import importlib

_NVIDIA_SUBPACKAGES = ("nvidia.cublas", "nvidia.cudnn", "nvidia.cuda_runtime")


def add_nvidia_dll_dirs():
    """Ajoute les dossiers bin/lib des paquets NVIDIA au PATH de recherche DLL Windows.
    Idempotent et silencieux : sans effet hors Windows, ou si un paquet est absent."""
    if not hasattr(os, "add_dll_directory"):
        return  # pas Windows : rien a faire

    for pkg_name in _NVIDIA_SUBPACKAGES:
        try:
            pkg = importlib.import_module(pkg_name)
        except ImportError:
            continue  # sous-paquet non installe, on continue sans lui

        pkg_file = getattr(pkg, "__file__", None)
        base_dirs = [os.path.dirname(pkg_file)] if pkg_file else list(getattr(pkg, "__path__", []))

        for base in base_dirs:
            for sub in ("bin", "lib"):
                d = os.path.join(base, sub)
                if os.path.isdir(d):
                    try:
                        os.add_dll_directory(d)
                    except (OSError, FileNotFoundError):
                        pass
