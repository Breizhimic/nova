"""
Résolution tolérante des noms d'applications + honnêteté de open_app.

Scénario réel qui a motivé ces tests (nova.log du 17 août) :
  « Est-ce que tu peux ouvrir BlockNotes et écrire bonjour ? »
Whisper avait transcrit « bloc-notes » en « BlockNotes ». L'alias ne
correspondait pas, on tombait dans le repli `start` de Windows, cmd affichait
« Le système ne peut trouver le fichier blocknotes » — et open_app renvoyait
quand même « J'ai lancé BlockNotes. ». Le modèle croyait l'action réussie et
enchaînait en tapant du texte dans une fenêtre inexistante.
"""

import sys
import types
import unittest

import _bootstrap  # noqa: F401

from core.tools.app_registry import resolve


class TestResolutionNoms(unittest.TestCase):
    def test_deformation_whisper(self):
        """Le cas exact du log."""
        self.assertEqual(resolve("BlockNotes"), "bloc notes")

    def test_variantes_bloc_notes(self):
        for nom in ("bloc-notes", "Bloc notes", "blocnote", "BLOC-NOTES"):
            self.assertEqual(resolve(nom), "bloc notes", nom)

    def test_accents_et_casse(self):
        self.assertEqual(resolve("Discorde"), "discord")
        self.assertEqual(resolve("blèndeur"), "blender")

    def test_alias_dans_une_phrase(self):
        self.assertEqual(resolve("ouvre chrome"), "chrome")

    def test_alias_le_plus_long_gagne(self):
        """« opera gx » ne doit pas être avalé par « opera »."""
        self.assertEqual(resolve("Opera GX"), "opera gx")
        self.assertEqual(resolve("opera"), "opera")

    def test_inconnu_reste_inconnu(self):
        """Pas de faux positif : mieux vaut None qu'une mauvaise application."""
        self.assertIsNone(resolve("machin inconnu"))
        self.assertIsNone(resolve("xyz"))
        self.assertIsNone(resolve(""))
        self.assertIsNone(resolve(None))

    def test_noms_courts_non_confondus(self):
        """« calc » et « code » sont proches : aucune tolérance sur les courts."""
        self.assertEqual(resolve("calc"), "calc")
        self.assertEqual(resolve("code"), "code")

    def test_processus_suit_la_resolution(self):
        from core.tools.app_registry import process_names
        self.assertIn("notepad.exe", process_names("BlockNotes"))


class TestOpenAppHonnete(unittest.TestCase):
    """open_app ne doit plus annoncer un succès qu'il n'a pas constaté."""

    def setUp(self):
        # pyautogui n'est pas requis par apps.py, mais l'import de core.tools
        # peut l'entraîner selon l'ordre : on saute proprement si indisponible.
        try:
            from core.tools import apps
        except Exception as e:                       # pragma: no cover
            self.skipTest(f"apps indisponible : {e}")
        self.apps = apps

    def _avec_start(self, returncode, sortie):
        """Remplace subprocess.run pour simuler la réponse de `start`."""
        import subprocess
        vrai_run, vrai_which = subprocess.run, self.apps.shutil.which

        def faux_run(*a, **k):
            return types.SimpleNamespace(returncode=returncode, stdout=sortie, stderr="")

        subprocess.run = faux_run
        self.apps.shutil.which = lambda *a, **k: None      # rien dans le PATH
        self.addCleanup(lambda: (setattr(subprocess, "run", vrai_run),
                                 setattr(self.apps.shutil, "which", vrai_which)))

    def test_echec_annonce_comme_echec(self):
        self._avec_start(1, "Le système ne peut trouver le fichier blabla.")
        r = self.apps.open_app("application qui n existe pas")
        self.assertIn("FAILED", r)
        self.assertNotIn("J'ai lancé", r)

    def test_erreur_sur_stdout_meme_avec_code_zero(self):
        """cmd renvoie parfois 0 en écrivant quand même l'erreur."""
        self._avec_start(0, "Le système ne peut trouver le fichier blabla.")
        self.assertIn("FAILED", self.apps.open_app("truc inexistant"))

    def test_succes_reste_un_succes(self):
        self._avec_start(0, "")
        r = self.apps.open_app("une app du menu demarrer")
        self.assertIn("Launched", r)
        self.assertNotIn("FAILED", r)


if __name__ == "__main__":
    unittest.main()
