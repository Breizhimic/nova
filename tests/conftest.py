"""Ajoute la racine du projet au sys.path pour que 'import core...' fonctionne,
que les tests soient lances via unittest ou pytest, depuis n'importe ou."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
