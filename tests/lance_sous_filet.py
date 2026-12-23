# -*- coding: utf-8 -*-
"""Suite complete dans un FILET : aucun vrai outil ne peut s'executer.

    python tests/lance_sous_filet.py

1. Pire ordre d'import : core.brain AVANT tout, lie au vrai registre.
2. Chaque handler reel est remplace par une fonction qui refuse et note l'appel.
Sort en erreur si un test echoue. `flip_coin` appele est normal (test_registry).
"""
import os
import sys
import unittest

racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(racine)
sys.path.insert(0, racine)
sys.path.insert(0, os.path.join(racine, "tests"))

from core.tools import registry
import core.brain  # noqa: F401

tentatives = []


def _refuse(nom):
    def f(args, ctx):
        tentatives.append(nom)
        raise RuntimeError(f"FILET : vrai outil {nom} appele par un test")
    return f


for nom in list(registry._HANDLERS):
    registry._HANDLERS[nom] = _refuse(nom)

suite = unittest.defaultTestLoader.discover(os.path.join(racine, "tests"),
                                            top_level_dir=os.path.join(racine, "tests"))
res = unittest.TextTestRunner(verbosity=0).run(suite)
print(f"\nOUTILS ENREGISTRES : {len(registry._HANDLERS)}")
print(f"SAUTES : {len(res.skipped)} {[str(t[0]).split()[0] for t in res.skipped][:8]}")
print(f"VRAIS OUTILS APPELES PAR LES TESTS : {tentatives or 'aucun'}")
sys.stdout.flush()
sys.exit(0 if res.wasSuccessful() else 1)
