"""
Tests du nettoyage de texte partagé (core/text_utils.py).

Ces cas verrouillent les differences voulues entre l'affichage et la voix,
ainsi que trois bugs corriges lors de la factorisation :
  - les chemins Windows n'etaient PAS raccourcis a l'oral (decoupe sur deux
    antislashs au lieu d'un) : Nova lisait « C deux points antislash… » ;
  - une URL contenant un « = » etait cassee avant d'etre remplacee ;
  - le code inline etait retire avant les blocs ```.
"""

import unittest

import _bootstrap  # noqa: F401

from core.text_utils import clean_for_display, clean_for_speech


class TestVoix(unittest.TestCase):
    def test_markdown_retire(self):
        out = clean_for_speech("Voici **un test** avec du `code`.")
        self.assertNotIn("*", out)
        self.assertNotIn("`", out)
        self.assertIn("un test", out)

    def test_url_remplacee(self):
        self.assertIn("the link", clean_for_speech("Va voir https://exemple.com/page"))

    def test_url_avec_parametres(self):
        """Le '=' d'une URL ne doit pas la casser avant son remplacement."""
        out = clean_for_speech("Regarde https://youtube.com/watch?v=abc123 stp")
        self.assertIn("the link", out)
        self.assertNotIn("abc123", out)

    def test_chemin_windows_raccourci(self):
        out = clean_for_speech("Ouvre C:\\Users\\moi\\Documents\\TD3.pdf maintenant")
        self.assertIn("TD3.pdf", out)
        self.assertNotIn("Users", out)

    def test_bloc_de_code_retire(self):
        out = clean_for_speech("Exemple :\n```python\nprint('x')\n```\nVoilà.")
        self.assertNotIn("print", out)
        self.assertIn("Voilà", out)

    def test_latex_prononcable(self):
        out = clean_for_speech(r"On a \frac{a}{b} et \alpha \leq 3")
        self.assertIn("a over b", out)
        self.assertIn("alpha", out)
        self.assertIn("less than or equal to", out)
        self.assertNotIn("\\", out)

    def test_puces_retirees(self):
        out = clean_for_speech("- premier\n- second")
        self.assertFalse(out.startswith("-"))


class TestAffichage(unittest.TestCase):
    def test_markdown_conserve(self):
        """L'interface rend le markdown : on ne doit PAS le retirer."""
        out = clean_for_display("Voici **un test** et une puce :\n- item")
        self.assertIn("**un test**", out)
        self.assertIn("- item", out)

    def test_titres_retires(self):
        self.assertNotIn("#", clean_for_display("# Titre\ntexte"))

    def test_latex_en_unicode(self):
        out = clean_for_display(r"\alpha \leq \infty")
        self.assertIn("α", out)
        self.assertIn("≤", out)
        self.assertIn("∞", out)

    def test_retours_ligne_preserves(self):
        self.assertIn("\n", clean_for_display("ligne un\nligne deux"))

    def test_chemin_windows_raccourci(self):
        self.assertIn("TD3.pdf", clean_for_display("Ouvre C:\\Docs\\TD3.pdf"))


class TestRobustesse(unittest.TestCase):
    def test_texte_vide(self):
        self.assertEqual(clean_for_speech(""), "")
        self.assertEqual(clean_for_display(""), "")

    def test_none(self):
        self.assertEqual(clean_for_speech(None), "")
        self.assertEqual(clean_for_display(None), "")


class TestFacadesInchangees(unittest.TestCase):
    """Les anciens points d'entree doivent continuer de fonctionner."""

    def test_speaker_delegue(self):
        from core.speaker import KokoroSpeaker
        s = KokoroSpeaker.__new__(KokoroSpeaker)
        self.assertIn("the link", s._clean_for_speech("voir https://x.fr"))


if __name__ == "__main__":
    unittest.main()
