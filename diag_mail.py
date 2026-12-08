"""
Diagnostic des boîtes mail de Nova.

À lancer AVANT d'essayer « Nova, fais le point sur mes mails » : si la connexion
ne passe pas, autant le savoir ici plutôt que d'entendre Nova s'excuser.

    python diag_mail.py

Ce script est en LECTURE SEULE. Il ne marque rien comme lu (BODY.PEEK), ne
déplace rien, ne supprime rien, et n'envoie aucun mail. Il se contente de :
  1. lister les boîtes configurées,
  2. tester la connexion IMAP de chacune,
  3. montrer comment Nova classerait tes derniers mails,
  4. vérifier qu'un dossier Corbeille est bien identifiable.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.tools import mail_tri  # noqa: E402


def titre(t):
    print()
    print(t)
    print("─" * len(t))


def main():
    titre("1. Boîtes configurées")
    boites = mail_tri.comptes()
    if not boites:
        print("  Aucune.")
        print()
        print("  Il manque les variables d'environnement. Dans PowerShell :")
        print('    setx NOVA_EMAIL_ADDRESS  "ton.adresse@laposte.net"')
        print('    setx NOVA_EMAIL_PASSWORD "ton-mot-de-passe"')
        print('    setx NOVA_EMAIL2_ADDRESS  "ton.adresse@gmail.com"')
        print('    setx NOVA_EMAIL2_PASSWORD "le-mot-de-passe-application-google"')
        print()
        print("  Puis FERME et ROUVRE le terminal : setx n'affecte pas la session")
        print("  en cours. Relance ensuite ce script.")
        return 1

    for b in boites:
        print(f"  [{b['rang']}] {b['addr']:38} via {b['imap']}")

    titre("2. Connexion IMAP")
    vivantes = []
    for b in boites:
        try:
            M = mail_tri._connexion(b)
            M.select("INBOX")
            code, data = M.uid("search", None, "UNSEEN")
            non_lus = len((data[0] or b"").split()) if code == "OK" else 0
            corbeille = mail_tri.trouver_dossier(M, "corbeille")
            M.logout()
            print(f"  OK    {b['addr']:38} {non_lus} non lus")
            print(f"        corbeille : {corbeille or 'INTROUVABLE (le tri sera refusé)'}")
            vivantes.append(b)
        except Exception as e:
            print(f"  ECHEC {b['addr']}")
            print(f"        {type(e).__name__}: {e}")
            print(f"        {_conseil(b['addr'], e)}")

    if not vivantes:
        return 1

    titre("3. Classement des 10 derniers mails")
    try:
        mails, comptes = mail_tri.fetch_recent(10)
    except Exception as e:
        print(f"  Lecture impossible : {e}")
        return 1

    if not mails:
        print("  Boîte vide.")
        return 0

    multi = len(vivantes) > 1
    for m in mails:
        marque = "  → proposé à la CORBEILLE" if m["supprimable"] else ""
        ou = f"[{m['compte'].split('@')[-1].split('.')[0]:8}] " if multi else ""
        print(f"  {ou}{m['categorie']:6} | {m['de'][:24]:24} | {m['sujet'][:42]:42}{marque}")
        print(f"  {' ' * len(ou)}       └─ {m['motif']}")

    r = mail_tri.resume(mails)
    titre("4. Résumé")
    print(f"  {r['perso']} personnels · {r['notif']} notifications · {r['pub']} publicités")
    print(f"  {r['supprimables']} mail(s) seraient proposés au tri.")
    print()
    print("  Relis la liste ci-dessus : si un mail À GARDER porte la mention")
    print("  « proposé à la CORBEILLE », ne valide pas le tri dans Nova et")
    print("  signale-le — les règles de classement sont ajustables.")
    return 0


def _conseil(adresse, erreur):
    """Piste de résolution selon le fournisseur et le message d'erreur."""
    domaine = adresse.split("@")[-1].lower()
    txt = str(erreur).lower()
    if "gmail" in domaine:
        if "credential" in txt or "auth" in txt or "username and password" in txt:
            return ("Gmail exige un MOT DE PASSE D'APPLICATION (16 caractères), pas "
                    "ton mot de passe habituel. Active d'abord la validation en deux "
                    "étapes, puis va sur https://myaccount.google.com/apppasswords")
        return "Vérifie que l'accès IMAP est activé dans les paramètres Gmail."
    if "laposte" in domaine:
        if "auth" in txt or "credential" in txt or "login" in txt:
            return ("laposte.net utilise ton mot de passe HABITUEL (pas de mot de "
                    "passe d'application). Vérifie-le, et que l'accès IMAP est "
                    "autorisé dans les paramètres de sécurité de ta boîte.")
        return "Serveur attendu : imap.laposte.net, port 993, SSL/TLS."
    return "Vérifie l'adresse, le mot de passe et le serveur IMAP."


if __name__ == "__main__":
    sys.exit(main())
