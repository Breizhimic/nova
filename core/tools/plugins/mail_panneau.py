"""
Plugin MAIL — compte rendu visuel et tri des publicités.

  mail_briefing   lit la boîte, classe, ouvre le PANNEAU et rend un résumé
                  structuré que Nova commente à l'oral
  mail_cleanup    déplace les publicités vers la Corbeille (ou l'Archive)

Ce plugin ne rédige ni n'envoie JAMAIS de réponse : c'est une limite posée par
l'utilisateur, pas un oubli. L'envoi reste dans comms.py, sur demande explicite.

Le tri s'appuie sur core/tools/mail_tri.py, qui protège les mails
transactionnels (factures, codes de connexion, commandes) même lorsqu'ils
portent un lien de désabonnement.
"""

import logging

from core.tools import mail_tri
from core.tools.plugin_api import Tool, make_schema
from core.ui_bridge import bridge as ui

log = logging.getLogger(__name__)

# Dernier briefing, pour que mail_cleanup sache sur quoi porter sans relire
# toute la boîte (et pour que « vas-y » suive juste après le compte rendu).
_DERNIER = {"mails": [], "compte": ""}


def _titre(resume):
    n = resume.get("non_lus") or resume.get("total") or 0
    if not n:
        return "Rien de nouveau"
    return f"{n} mail{'s' if n > 1 else ''} to look at"


def _mail_briefing(args, ctx):
    try:
        count = max(5, min(int(args.get("count") or 15), 40))
    except (TypeError, ValueError):
        count = 15
    non_lus = bool(args.get("non_lus_seulement", False))

    try:
        mails, compte = mail_tri.fetch_recent(count, args.get("account", ""), non_lus)
    except Exception as e:
        return f"I couldn't read the mailbox: {e}"

    if not mails:
        ui.hide_panel()
        return "No new mail."

    resume = mail_tri.resume(mails)
    _DERNIER["mails"] = mails
    _DERNIER["compte"] = compte

    # --- Le PANNEAU : Nova change d'interface le temps du compte rendu ---
    try:
        ui.show_panel("mail_briefing", {
            "titre": _titre(resume),
            "compte": compte,
            "resume": resume,
            "comptes": len(set(m.get("compte") for m in mails)),
            "mails": mails,
        })
    except Exception as e:
        log.info(f"[MAIL] Panneau non affiche ({e}) : le compte rendu reste vocal.")

    # --- Le texte pour le MODELE : il commente, il ne recite pas ---
    plusieurs = "+" in compte
    lignes = [f"Mailbox{'s' if plusieurs else ''} {compte} — {resume['total']} mails "
              f"({resume['perso']} personal, {resume['notif']} notifications, "
              f"{resume['pub']} ads, {resume['non_lus']} unread).",
              "The visual panel is already on screen: do not read the list "
              "aloud, COMMENT on it in two or three sentences.",
              ""]
    for m in mails:
        if m["categorie"] == "perso":
            ou = f" (on {m['compte']})" if plusieurs else ""
            lignes.append(f"[PERSONNEL] {m['de']}{ou} — {m['sujet']} : {m['extrait']}")
    notifs = [m for m in mails if m["categorie"] == "notif"]
    if notifs:
        lignes.append(f"[NOTIFICATIONS] {', '.join(m['de'] for m in notifs[:6])}")
    if resume["supprimables"]:
        lignes.append(f"[TRI] {resume['supprimables']} ads can go to the "
                      f"bin. Offer it in one sentence and wait for approval.")
    return "\n".join(lignes)


def _mail_cleanup(args, ctx):
    """Déplace les publicités repérées. Rien n'est effacé définitivement."""
    genre = (args.get("destination") or "corbeille").strip().lower()
    if genre not in ("corbeille", "archive"):
        genre = "corbeille"

    mails = _DERNIER["mails"]
    if not mails:
        return ("I don't have a recent summary. Ask me for a mail "
                "briefing first.")

    # La sélection affichée à l'écran fait foi : si tu as décoché des lignes à
    # la souris, « vas-y » n'emporte que ce qui reste coché.
    proposes = {m["cle"] for m in mails if m.get("supprimable")}
    if not proposes:
        return "There are no ads to move out."
    # None = pas de panneau, tout est propose. Liste VIDE = tu as tout decoche :
    # elle retombait aussi sur « tout », et chaque mail garde partait.
    coches = ui.panel_selection()
    selection = proposes if coches is None else set(coches) & proposes
    if not selection:
        return "Nothing is checked, so I didn't move anything."

    try:
        # Pas de filtre de compte ici : chaque clé porte déjà sa boîte
        # ("<rang>:<uid>"), et _DERNIER["compte"] peut valoir « a@x + b@y »
        # quand plusieurs boîtes ont été fusionnées.
        n, erreur, dossier = mail_tri.move_to(sorted(selection), genre)
    except Exception as e:
        return f"Sorting failed: {e}"
    if erreur:
        return erreur

    # Ce qui est parti ne doit plus être proposé une seconde fois.
    _DERNIER["mails"] = [m for m in mails if m["cle"] not in selection]
    try:
        ui.hide_panel()
    except Exception:
        pass
    verbe = "to the bin" if genre == "corbeille" else "to the archive"
    return (f"Moved {n} ad{'s' if n > 1 else ''} {verbe} "
            f"(folder {dossier}). Everything stays recoverable.")


TOOLS = [
    Tool("mail_briefing", make_schema(
        "mail_briefing",
        "Fait le point sur les mails reçus : lit la boîte, classe en personnels / "
        "notifications / ads, et AFFICHE un panneau visuel dédié. A utiliser "
        "pour « compte rendu de mes mails », « quoi de neuf dans ma boîte », « fais "
        "le tri ». Regarde TOUTES les boîtes configurées. Ne marque aucun mail comme lu.",
        {"type": "object", "properties": {
            "count": {"type": "integer", "description": "Nombre de mails à examiner (défaut 15)"},
            "non_lus_seulement": {"type": "boolean",
                                  "description": "Ne regarder que les mails non lus"},
            "account": {"type": "string",
                        "description": "Pour ne regarder QU'UNE boîte : 'gmail', 'laposte'. "
                                       "Vide = toutes les boîtes configurées, fusionnées."}}}),
        _mail_briefing),

    Tool("mail_cleanup", make_schema(
        "mail_cleanup",
        "Déplace vers la Corbeille les publicités repérées par le dernier "
        "mail_briefing. A utiliser quand l'utilisateur accepte le tri proposé "
        "(« vas-y », « supprime-les », « fais le ménage »). Rien n'est effacé "
        "définitivement et aucun mail transactionnel n'est touché.",
        {"type": "object", "properties": {
            "destination": {"type": "string", "enum": ["corbeille", "archive"],
                            "description": "corbeille (défaut) ou archive"}}}),
        _mail_cleanup, destructive=True),
]
