"""
Reponses calculees puis perdues en route.

- Notification d'un minuteur : « Time's up! » etait colle dans une chaine
  PowerShell entre apostrophes. Le script ne se lisait plus, rien ne s'affichait.
- Description de l'ecran : le filtre anti-raisonnement effacait des phrases
  anglaises normales, et Nova disait « I couldn't describe the screen clearly. »
"""

import unittest
from unittest import mock

import _bootstrap  # noqa: F401

try:
    from core.tools import _builtin_impl as impl
    from core.tools.screen import _clean_vision_output
except Exception as e:  # hors du venv : pyautogui absent
    raise unittest.SkipTest(f"dependances absentes ({e})")


class TestNotificationWindows(unittest.TestCase):
    def test_le_texte_ne_passe_jamais_dans_le_script(self):
        # winsound et Popen doubles : ni sonnerie ni notification pendant les tests.
        with mock.patch.dict("sys.modules", {"winsound": mock.MagicMock()}), \
                mock.patch("subprocess.Popen") as popen:
            impl._notify_windows("Pates d'Ewen", "Time's up!")
        script = popen.call_args.args[0][-1]
        env = popen.call_args.kwargs["env"]
        self.assertNotIn("Time's", script)
        self.assertNotIn("Pates", script)
        self.assertEqual(script.count("'") % 2, 0)
        self.assertEqual((env["NOVA_TITRE"], env["NOVA_MESSAGE"]), ("Pates d'Ewen", "Time's up!"))


class TestDescriptionDeLEcran(unittest.TestCase):
    def test_une_description_normale_est_gardee(self):
        for phrase in ("The image is a screenshot of VS Code with a Python file open.",
                       "Looking at your screen, you have Chrome open on YouTube.",
                       "Let me describe it: a spreadsheet with three columns."):
            with self.subTest(phrase):
                self.assertEqual(_clean_vision_output(phrase), phrase)

    def test_le_raisonnement_a_voix_haute_est_retire(self):
        sortie = _clean_vision_output(
            "The user wants a description of the screen.\nVS Code is open on brain.py.")
        self.assertEqual(sortie, "VS Code is open on brain.py.")

    def test_sortie_vide_dite_honnetement(self):
        self.assertIn("couldn't describe", _clean_vision_output("<think>hm</think>"))


if __name__ == "__main__":
    unittest.main()
