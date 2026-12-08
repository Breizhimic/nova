"""
Deezer (core/tools/plugins/deezer.py) — lancer VRAIMENT la musique.

Scénario réel (nova.log, 25/10) : « mets Bigflo et Oli » ouvrait la page de
l'artiste dans le NAVIGATEUR, sans rien jouer ; l'outil disait « Opened », et
le modèle a répondu « playing your favorite Bigflo & Oli tracks now ». Faux.
« Mets mes coups de cœur » : aucun outil ne savait ce que c'était.

Aucun vrai Deezer ici : os.startfile, le réseau et le lecteur de Windows
(PowerShell) sont des doublures — un test ne doit jamais rien lancer sur le PC.
"""

import os
import unittest
from unittest import mock

import _bootstrap  # noqa: F401

from core.tools.plugins import deezer


class _Rep:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


ARTISTE = {"data": [{"id": 5497121, "name": "Bigflo & Oli", "link": "https://www.deezer.com/artist/5497121"}]}
TITRE = {"data": [{"id": 3884482901, "title": "Picasso", "artist": {"name": "Bigflo & Oli"}}]}
PLAYLISTS = {"data": [{"id": 111, "title": "Rap", "is_loved_track": False},
                      {"id": 999, "title": "Coups de cœur", "is_loved_track": True}]}


class _Base(unittest.TestCase):
    def setUp(self):
        # Doublures posées AVANT tout appel : jamais de vrai Deezer, jamais de navigateur.
        self.ouvert = []
        p1 = mock.patch("os.startfile", side_effect=self.ouvert.append, create=True)
        p2 = mock.patch("webbrowser.open")
        self.navigateur = p2.start()
        p1.start()
        self.addCleanup(mock.patch.stopall)

    def _lance(self, args, reponses, lecteur):
        appels_lecteur = []

        def _lect(**kw):
            appels_lecteur.append(kw)
            return lecteur(kw)

        with mock.patch("requests.get", side_effect=lambda url, **k: _Rep(reponses(url))), \
                mock.patch.object(deezer, "_lecteur", side_effect=_lect, create=True):
            return deezer._deezer_control(args, {}), appels_lecteur


class TestLecture(_Base):
    def test_artiste_joue_dans_l_appli(self):
        """Le scénario réel, corrigé : appli Deezer, lecture vérifiée."""
        msg, lect = self._lance({"query": "Bigflo et Oli", "type": "artist"},
                                lambda url: ARTISTE,
                                lambda kw: (True, "Playing", "Bigflo & Oli - Picasso"))
        self.assertEqual(self.ouvert, ["deezer://www.deezer.com/artist/5497121?autoplay=true"])
        self.navigateur.assert_not_called()
        self.assertEqual(msg, "Playing Bigflo & Oli on Deezer.")
        self.assertEqual(lect[-1]["attendu"], "Bigflo & Oli")
        self.assertTrue(lect[-1]["jouer"], "relancer la lecture si l'appli s'arrête sur la page")

    def test_titre_attendu_dans_le_lecteur(self):
        msg, lect = self._lance({"query": "Picasso Bigflo", "type": "track"},
                                lambda url: TITRE,
                                lambda kw: (True, "Playing", "Bigflo & Oli - Picasso"))
        self.assertEqual(lect[-1]["attendu"], "Picasso")
        self.assertIn("Playing Picasso by Bigflo & Oli", msg)

    def test_ne_pretend_jamais_que_ca_joue(self):
        """Une AUTRE musique joue (vu en essai) : ce n'est pas un succès."""
        msg, _ = self._lance({"query": "Bigflo et Oli", "type": "artist"},
                             lambda url: ARTISTE,
                             lambda kw: (False, "Playing", "Sewerslvt - Blacklight"))
        self.assertTrue(msg.startswith("FAILED:"), msg)
        self.assertIn("NOT playing", msg)

    def test_lecteur_illisible_dit_ouvert_pas_joue(self):
        msg, _ = self._lance({"query": "Bigflo et Oli", "type": "artist"},
                             lambda url: ARTISTE, lambda kw: None)
        self.assertNotIn("Playing", msg)
        self.assertIn("opened", msg.lower())

    def test_sans_appli_repli_navigateur(self):
        os.startfile.side_effect = OSError("pas d'association")
        msg, _ = self._lance({"query": "Bigflo et Oli", "type": "artist"},
                             lambda url: ARTISTE, lambda kw: None)
        self.navigateur.assert_called_once_with(
            "https://www.deezer.com/artist/5497121?autoplay=true")
        self.assertIn("browser", msg)

    def test_rien_trouve(self):
        msg, _ = self._lance({"query": "zzz", "type": "track"},
                             lambda url: {"data": []}, lambda kw: None)
        self.assertTrue(msg.startswith("FAILED:"))
        self.assertEqual(self.ouvert, [])


class TestCoupsDeCoeur(_Base):
    def test_profil_inconnu_le_dit(self):
        with mock.patch.object(deezer, "_profil_deezer", return_value="", create=True):
            msg, _ = self._lance({"type": "favorites"}, lambda url: {}, lambda kw: None)
        self.assertTrue(msg.startswith("FAILED:"))
        self.assertIn("config.yaml", msg)
        self.assertEqual(self.ouvert, [])

    def test_joue_la_playlist_des_titres_aimes(self):
        with mock.patch.object(deezer, "_profil_deezer", return_value="123456", create=True):
            msg, _ = self._lance({"type": "favorites"},
                                 lambda url: PLAYLISTS if "user/123456/playlists" in url else {},
                                 lambda kw: (True, "Playing", "Orelsan - Basique"))
        self.assertEqual(self.ouvert, ["deezer://www.deezer.com/playlist/999?autoplay=true"])
        self.assertEqual(msg, "Playing your favourites on Deezer.")

    def test_profil_depuis_un_lien(self):
        with mock.patch("core.config.load_config",
                        return_value={"deezer": {"profil": "https://www.deezer.com/fr/profile/123456"}}):
            self.assertEqual(deezer._profil_deezer(), "123456")


if __name__ == "__main__":
    unittest.main()
