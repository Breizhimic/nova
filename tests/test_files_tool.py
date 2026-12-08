import os
import tempfile
import unittest
import _bootstrap  # noqa: F401

from core.tools import files_tool as ft


class TestSearchFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nova_test_")
        # Arborescence de test
        os.makedirs(os.path.join(self.tmp, "Probabilites"), exist_ok=True)
        for rel in ["TD3.pdf", "Probabilites/TD3.pdf", "Probabilites/cours_proba.pdf",
                    "notes.txt"]:
            p = os.path.join(self.tmp, rel)
            with open(p, "w", encoding="utf-8") as f:
                f.write("x")
        ft.configure(read_dirs=[self.tmp], write_dirs=[self.tmp])

    def test_index_construit(self):
        ft.search_files("notes.txt")
        self.assertTrue(ft._INDEX, "l'index doit etre rempli apres une recherche")

    def test_exact_unique(self):
        res = ft.search_files("notes.txt")
        self.assertTrue(res.startswith("File found: "))
        self.assertIn("notes.txt", res)

    def test_plusieurs_avec_tag_exact(self):
        res = ft.search_files("TD3.pdf")
        self.assertIn("[EXACT]", res)

    def test_filtre_dossier(self):
        res = ft.search_files("TD3.pdf", folder="Probabilites")
        self.assertIn("Probabilites", res)

    def test_partiel(self):
        res = ft.search_files("proba")
        self.assertIn("cours_proba.pdf", res)

    def test_flou(self):
        # 'note' (sans s) doit retrouver 'notes.txt' via le repli flou
        res = ft.search_files("note.txt")
        self.assertIn("notes.txt", res)

    def test_invalidation_apres_creation(self):
        ft.search_files("notes.txt")  # construit l'index
        nouveau = os.path.join(self.tmp, "nouveau.txt")
        ft.create_file(nouveau, "hello")
        res = ft.search_files("nouveau.txt")
        self.assertIn("nouveau.txt", res)


if __name__ == "__main__":
    unittest.main()
