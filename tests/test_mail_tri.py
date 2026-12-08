"""
Classement des mails (core/tools/mail_tri.py).

Ces tests ne touchent aucune boîte réelle : `classify` est une fonction pure.
Ce qu'ils verrouillent, c'est surtout la SÉCURITÉ du tri — un faux positif ici
envoie une facture ou un code de connexion à la corbeille.
"""

import unittest

import _bootstrap  # noqa: F401

from core.tools.mail_tri import (_decode, _extrait, _nom_expediteur, classify,
                                 resume)


def _mail(**kw):
    base = {"de": "Camille Durand", "adresse": "camille@exemple.fr",
            "sujet": "Une question", "extrait": "Bonjour, ...",
            "desabonnement": False, "precedence": ""}
    base.update(kw)
    return base


class TestSecuriteDuTri(unittest.TestCase):
    """Rien de transactionnel ne doit JAMAIS devenir supprimable."""

    def test_facture_avec_desabonnement_protegee(self):
        """Cas piège : beaucoup de factures portent un List-Unsubscribe."""
        c = classify(_mail(sujet="Votre facture de mai est disponible",
                           desabonnement=True, adresse="noreply@operateur.fr"))
        self.assertFalse(c["supprimable"])
        self.assertEqual(c["categorie"], "notif")

    def test_transactionnels_proteges(self):
        cas = [
            "Votre commande a été expédiée",
            "Code de vérification : 481920",
            "Nouvelle connexion à votre compte",
            "Rappel de paiement — échéance du 30",
            "Votre reçu Deezer",
            "Convocation à l'examen de janvier",
            "Vos résultats du semestre",
            "Suivi de votre colis",
        ]
        for sujet in cas:
            c = classify(_mail(sujet=sujet, desabonnement=True, precedence="bulk"))
            self.assertFalse(c["supprimable"], f"« {sujet} » ne doit pas être supprimable")

    def test_mail_personnel_jamais_supprimable(self):
        c = classify(_mail(sujet="On se voit jeudi ?",
                           extrait="Salut, tu es dispo jeudi pour le TD ?"))
        self.assertEqual(c["categorie"], "perso")
        self.assertFalse(c["supprimable"])


class TestDetectionPub(unittest.TestCase):
    def test_lien_desabonnement_suffit(self):
        """Le marqueur normalisé de l'envoi de masse."""
        c = classify(_mail(sujet="Les nouveautés du mois", desabonnement=True))
        self.assertEqual(c["categorie"], "pub")
        self.assertTrue(c["supprimable"])
        self.assertIn("unsubscribe", c["motif"])

    def test_precedence_bulk(self):
        c = classify(_mail(sujet="Notre sélection", precedence="bulk"))
        self.assertEqual(c["categorie"], "pub")
        self.assertTrue(c["supprimable"])

    def test_deux_indices_sans_entete(self):
        """Expéditeur automatique + objet promotionnel = publicité."""
        c = classify(_mail(adresse="newsletter@boutique.fr",
                           sujet="-50% sur tout le site, dernière chance !"))
        self.assertEqual(c["categorie"], "pub")
        self.assertTrue(c["supprimable"])

    def test_un_seul_indice_ne_suffit_pas(self):
        """Prudence : un seul signal ne justifie pas une suppression."""
        c = classify(_mail(adresse="no-reply@banque.fr", sujet="Information"))
        self.assertFalse(c["supprimable"])

    def test_objet_promo_seul_reste_prudent(self):
        c = classify(_mail(adresse="marie@gmail.com",
                           sujet="Profite de ma réduction chez le libraire"))
        self.assertFalse(c["supprimable"])


class TestNotifications(unittest.TestCase):
    def test_notification_rangee_mais_conservee(self):
        c = classify(_mail(adresse="notifications@github.com",
                           sujet="Nouveau commentaire sur votre issue"))
        self.assertEqual(c["categorie"], "notif")
        self.assertFalse(c["supprimable"])

    def test_github_avec_desabonnement_protege(self):
        """GitHub envoie un List-Unsubscribe : il ne doit PAS finir en pub."""
        c = classify(_mail(de="GitHub", adresse="notifications@github.com",
                           sujet="[breizhimic/nova] Nouveau commentaire sur l'issue #12",
                           desabonnement=True))
        self.assertEqual(c["categorie"], "notif")
        self.assertFalse(c["supprimable"])

    def test_connexion_protegee(self):
        c = classify(_mail(adresse="alerte@banquepopulaire.fr",
                           sujet="Nouvelle connexion détectée sur votre compte",
                           desabonnement=True))
        self.assertFalse(c["supprimable"])


class TestMarketingDeguise(unittest.TestCase):
    """Le marketing emprunte le vocabulaire transactionnel pour passer."""

    def test_commande_avec_promo_reste_une_pub(self):
        c = classify(_mail(de="Uber Eats", adresse="no-reply@uber.com",
                           sujet="Ta commande te manque ? -10 EUR ce soir",
                           desabonnement=True, precedence="bulk"))
        self.assertEqual(c["categorie"], "pub")
        self.assertTrue(c["supprimable"])

    def test_vraie_confirmation_de_commande_protegee(self):
        c = classify(_mail(sujet="Confirmation de votre commande n°8821",
                           desabonnement=True))
        self.assertFalse(c["supprimable"])

    def test_liste_de_souhaits_est_une_pub(self):
        c = classify(_mail(de="Steam", adresse="noreply@steampowered.com",
                           sujet="Soldes d'été : votre liste de souhaits en promo",
                           desabonnement=True))
        self.assertTrue(c["supprimable"])

    def test_alerte_bon_plan_nest_pas_une_notification(self):
        """« alerte » ne doit pas servir de laissez-passer au marketing."""
        c = classify(_mail(de="Boutique", adresse="promo@boutique.fr",
                           sujet="Alerte bon plan : -50% ce week-end",
                           desabonnement=True))
        self.assertTrue(c["supprimable"])


class TestDecodage(unittest.TestCase):
    def test_entete_mime(self):
        self.assertEqual(_decode("=?UTF-8?B?Q2Fmw6k=?="), "Café")

    def test_nom_expediteur(self):
        self.assertEqual(_nom_expediteur('"Camille Durand" <c@x.fr>'), "Camille Durand")
        self.assertEqual(_nom_expediteur("<seul@x.fr>"), "seul@x.fr")

    def test_extrait_nettoie(self):
        out = _extrait("<p>Bonjour</p>\n\n  voir https://x.fr/abc   maintenant")
        self.assertNotIn("<p>", out)
        self.assertNotIn("http", out)
        self.assertIn("Bonjour", out)

    def test_extrait_tronque(self):
        self.assertLessEqual(len(_extrait("a" * 500, taille=50)), 51)

    def test_texte_vide(self):
        self.assertEqual(_extrait(""), "")
        self.assertEqual(_decode(""), "")


class TestResume(unittest.TestCase):
    def test_compteurs(self):
        mails = [
            dict(classify(_mail(sujet="Salut")), non_lu=True),
            dict(classify(_mail(sujet="Promo", desabonnement=True)), non_lu=True),
            dict(classify(_mail(sujet="Soldes", desabonnement=True)), non_lu=False),
            dict(classify(_mail(sujet="Votre facture", desabonnement=True)), non_lu=True),
        ]
        r = resume(mails)
        self.assertEqual(r["total"], 4)
        self.assertEqual(r["pub"], 2)
        self.assertEqual(r["supprimables"], 2)
        self.assertEqual(r["non_lus"], 3)
        self.assertEqual(r["perso"], 1)


class TestMultiComptes(unittest.TestCase):
    """Un UID n'a de sens que sur son propre serveur : la clé « rang:uid »
    évite qu'un tri sur Gmail aille supprimer le mail 412 de laposte."""

    def setUp(self):
        import os
        self._sauve = dict(os.environ)
        for k in list(os.environ):
            if k.startswith("NOVA_EMAIL") or k.startswith("NOVA_IMAP"):
                del os.environ[k]

    def tearDown(self):
        import os
        os.environ.clear()
        os.environ.update(self._sauve)

    def test_deux_comptes_detectes(self):
        import os
        from core.tools.mail_tri import comptes
        os.environ.update({
            "NOVA_EMAIL_ADDRESS": "moi@laposte.net", "NOVA_EMAIL_PASSWORD": "x",
            "NOVA_EMAIL2_ADDRESS": "moi@gmail.com", "NOVA_EMAIL2_PASSWORD": "y"})
        c = comptes()
        self.assertEqual([x["addr"] for x in c], ["moi@laposte.net", "moi@gmail.com"])
        self.assertEqual([x["rang"] for x in c], [0, 1])
        self.assertEqual(c[1]["imap"], "imap.gmail.com")

    def test_filtre_par_indice(self):
        import os
        from core.tools.mail_tri import comptes
        os.environ.update({
            "NOVA_EMAIL_ADDRESS": "moi@laposte.net", "NOVA_EMAIL_PASSWORD": "x",
            "NOVA_EMAIL2_ADDRESS": "moi@gmail.com", "NOVA_EMAIL2_PASSWORD": "y"})
        self.assertEqual([x["addr"] for x in comptes("gmail")], ["moi@gmail.com"])
        self.assertEqual([x["addr"] for x in comptes("laposte")], ["moi@laposte.net"])

    def test_compte_sans_mot_de_passe_ignore(self):
        import os
        from core.tools.mail_tri import comptes
        os.environ["NOVA_EMAIL_ADDRESS"] = "moi@laposte.net"   # pas de mot de passe
        self.assertEqual(comptes(), [])

    def test_domaine_inconnu_ignore(self):
        import os
        from core.tools.mail_tri import comptes
        os.environ.update({"NOVA_EMAIL_ADDRESS": "moi@domaine-exotique.zz",
                           "NOVA_EMAIL_PASSWORD": "x"})
        self.assertEqual(comptes(), [], "sans hôte IMAP connu, le compte est ignoré")

    def test_hote_imap_force(self):
        import os
        from core.tools.mail_tri import comptes
        os.environ.update({"NOVA_EMAIL_ADDRESS": "moi@domaine-exotique.zz",
                           "NOVA_EMAIL_PASSWORD": "x",
                           "NOVA_IMAP_HOST": "imap.exotique.zz"})
        self.assertEqual(comptes()[0]["imap"], "imap.exotique.zz")

    def test_cles_regroupees_par_boite(self):
        """move_to doit ouvrir une session par boîte, pas mélanger les UID."""
        import os
        from core.tools import mail_tri
        os.environ.update({
            "NOVA_EMAIL_ADDRESS": "moi@laposte.net", "NOVA_EMAIL_PASSWORD": "x",
            "NOVA_EMAIL2_ADDRESS": "moi@gmail.com", "NOVA_EMAIL2_PASSWORD": "y"})
        vues = []

        class FauxIMAP:
            def __init__(self, hote): vues.append(hote)
            def login(self, *a): pass
            def select(self, *a): pass
            def list(self): return "OK", [b'(\\HasNoChildren \\Trash) "/" "Corbeille"']
            def uid(self, cmd, *a): return "OK", [b""]
            def expunge(self): pass
            def logout(self): pass

        vrai = mail_tri.imaplib.IMAP4_SSL
        mail_tri.imaplib.IMAP4_SSL = FauxIMAP
        try:
            n, erreur, dossier = mail_tri.move_to(["0:11", "0:12", "1:99"])
        finally:
            mail_tri.imaplib.IMAP4_SSL = vrai

        self.assertEqual(n, 3)
        self.assertEqual(sorted(vues), ["imap.gmail.com", "imap.laposte.net"])
        self.assertEqual(dossier, "Corbeille")

    def test_cle_sans_rang_retombe_sur_la_principale(self):
        """Compatibilité : une clé « 42 » nue vise la boîte principale."""
        import os
        from core.tools import mail_tri
        os.environ.update({"NOVA_EMAIL_ADDRESS": "moi@laposte.net",
                           "NOVA_EMAIL_PASSWORD": "x"})
        vues = []

        class FauxIMAP:
            def __init__(self, hote): vues.append(hote)
            def login(self, *a): pass
            def select(self, *a): pass
            def list(self): return "OK", [b'(\\HasNoChildren \\Trash) "/" "Trash"']
            def uid(self, cmd, *a): return "OK", [b""]
            def expunge(self): pass
            def logout(self): pass

        vrai = mail_tri.imaplib.IMAP4_SSL
        mail_tri.imaplib.IMAP4_SSL = FauxIMAP
        try:
            n, _, _ = mail_tri.move_to(["42"])
        finally:
            mail_tri.imaplib.IMAP4_SSL = vrai
        self.assertEqual(n, 1)
        self.assertEqual(vues, ["imap.laposte.net"])


class TestDossierCorbeille(unittest.TestCase):
    """Le nom du dossier varie selon le serveur : on suit l'attribut IMAP."""

    class _FauxM:
        def __init__(self, lignes): self._l = lignes
        def list(self): return "OK", self._l

    def test_attribut_special_prioritaire(self):
        from core.tools.mail_tri import trouver_dossier
        m = self._FauxM([
            b'(\\HasNoChildren) "/" "Boite perso"',
            b'(\\HasNoChildren \\Trash) "/" "INBOX.Corbeille"',
        ])
        self.assertEqual(trouver_dossier(m), "INBOX.Corbeille")

    def test_repli_sur_le_nom(self):
        from core.tools.mail_tri import trouver_dossier
        m = self._FauxM([b'(\\HasNoChildren) "/" "Trash"'])
        self.assertEqual(trouver_dossier(m), "Trash")

    def test_aucun_dossier_trouve(self):
        from core.tools.mail_tri import trouver_dossier
        m = self._FauxM([b'(\\HasNoChildren) "/" "Perso"'])
        self.assertIsNone(trouver_dossier(m))


# EN FIN DE FICHIER, et nulle part ailleurs : Python execute de haut en bas, donc
# un unittest.main() place au milieu ne voit que les classes deja definies. Il
# etait ici apres TestResume : `python tests/test_mail_tri.py` annoncait « OK »
# en sautant TestMultiComptes et TestDossierCorbeille — soit exactement les tests
# qui empechent qu'un tri sur une boite aille supprimer un mail sur une autre.
if __name__ == "__main__":
    unittest.main()
