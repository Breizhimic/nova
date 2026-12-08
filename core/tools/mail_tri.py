"""
Lecture, classement et tri de la boîte mail.

Trois responsabilités, volontairement séparées de comms.py (qui reste le plugin
« envoyer / lire un mail ») :

  fetch_recent(...)   récupère les derniers mails SANS les marquer comme lus
  classify(mail)      range chaque mail en perso / notif / pub, avec un motif
  move_to(...)        déplace des mails vers la Corbeille ou un dossier

RÈGLE ABSOLUE DE CE MODULE : il ne rédige ni n'envoie JAMAIS de réponse.
Lecture, compte rendu et rangement, rien d'autre.

Sécurité du tri :
  - on ne supprime jamais définitivement : on COPIE vers la Corbeille avant de
    retirer de la boîte de réception. Le mail reste récupérable ;
  - un mail « transactionnel » (facture, commande, sécurité, livraison...) n'est
    JAMAIS proposé à la suppression, même s'il porte un lien de désabonnement ;
  - la détection s'appuie d'abord sur l'en-tête List-Unsubscribe, le marqueur
    normalisé de l'envoi de masse : gratuit, instantané, sans appel au modèle.
"""

import email
import imaplib
import logging
import os
import re
from email.header import decode_header, make_header

log = logging.getLogger(__name__)

# Fournisseur -> serveur IMAP (repris de comms.py, meme table)
_IMAP_HOSTS = {
    "laposte.net": "imap.laposte.net",
    "gmail.com": "imap.gmail.com",
    "outlook.com": "outlook.office365.com",
    "hotmail.com": "outlook.office365.com",
    "yahoo.com": "imap.mail.yahoo.com",
    "orange.fr": "imap.orange.fr",
    "free.fr": "imap.free.fr",
}

# --- Signaux de PUBLICITE -----------------------------------------------------
_EXPEDITEURS_PUB = re.compile(
    r"(no[-_.]?reply|newsletter|news@|promo|marketing|mailing|campagne|"
    r"communication|contact@news|hello@|bonjour@|offres?@|deals?@)", re.I)

_SUJETS_PUB = re.compile(
    r"(\-\s?\d{1,3}\s?(%|€|eur\b|euros)|\d{1,2}\s?%\s?(de\s)?(remise|r[ée]duction)|"
    r"soldes?|promo(tion)?s?|black\s?friday|french\s?days|ventes?\s?priv[ée]es?|"
    r"derni[eè]re\s?chance|offre\s?(exclusive|sp[ée]ciale|limit[ée]e)|"
    r"exclusivit[ée]|nouveaut[ée]s?|d[ée]couvrez|profitez|ne\s?ratez\s?pas|"
    r"jusqu'?[aà]\s?\-?\d+|gratuit|cadeau|newsletter|"
    r"te\s?manque|reviens|on\s?t'?offre|rien\s?que\s?pour\s?(toi|vous)|"
    r"liste\s?de\s?souhaits|panier\s?(abandonn[ée]|vous\s?attend))", re.I)

# --- Signaux TRANSACTIONNELS : ne JAMAIS proposer a la suppression ------------
# Ces mails portent souvent un List-Unsubscribe alors qu'ils sont importants
# (confirmation de commande, alerte bancaire, code de connexion, convocation).
#
# Deux niveaux, parce qu'un mot comme « commande » sert AUSSI d'accroche
# marketing (« ta commande te manque ? -10 € ce soir »). Un signal FORT protege
# quoi qu'il arrive ; un signal FAIBLE cede si l'objet est clairement
# promotionnel.
_TRANSACTIONNEL_FORT = re.compile(
    r"(facture|re[cç]u\b|paiement|pr[ée]l[eè]vement|virement|remboursement|"
    r"livraison|colis|exp[ée]di[ée]|num[ée]ro\s?de\s?suivi|"
    r"mot\s?de\s?passe|s[ée]curit[ée]|connexion|authentification|"
    r"code\s?(de\s)?(v[ée]rification|confirmation)|double\s?authentification|"
    r"convocation|r[ée]sultats?\b|bulletin|examen|relev[ée]|"
    r"contrat|r[ée]siliation|[ée]ch[ée]ance|rappel\s?de\s?paiement|"
    r"rendez[-\s]?vous|confirmation\s?de)", re.I)

_TRANSACTIONNEL_FAIBLE = re.compile(
    r"(commande|inscription|dossier|demande|compte)", re.I)

# --- Signaux de NOTIFICATION automatique (ni pub, ni conversation) ------------
# Volontairement SPECIFIQUE : un « alerte bon plan » commercial ne doit pas se
# faire passer pour une notification et echapper au tri.
_NOTIFICATION = re.compile(
    r"(github|gitlab|atlassian|jira|trello|notion|slack|linkedin|"
    r"nouvelle?\s?connexion|s'?est\s?connect[ée]|activit[ée]\s?(inhabituelle|"
    r"suspecte|de\s?votre\s?compte)|"
    r"nouveau\s?(message|commentaire)|vous\s?a\s?(mentionn[ée]|r[ée]pondu|invit[ée])|"
    r"\[.+/.+\]|issue\s?#\d+|pull\s?request)", re.I)

CATEGORIES = ("perso", "notif", "pub")


# ---------------------------------------------------------------------------
# Décodage
# ---------------------------------------------------------------------------
def _decode(valeur: str) -> str:
    """Décode un en-tête MIME (=?UTF-8?B?...?=) en texte lisible."""
    if not valeur:
        return ""
    try:
        return str(make_header(decode_header(valeur)))
    except Exception:
        try:
            return "".join(
                t.decode(enc or "utf-8", "replace") if isinstance(t, bytes) else t
                for t, enc in decode_header(valeur))
        except Exception:
            return valeur


def _nom_expediteur(from_brut: str) -> str:
    """« Camille Durand <c@x.fr> » -> « Camille Durand ». À défaut, l'adresse."""
    brut = _decode(from_brut).strip()
    m = re.match(r'^\s*"?([^"<]+?)"?\s*<', brut)
    if m and m.group(1).strip():
        return m.group(1).strip()
    m = re.search(r"<([^>]+)>", brut)
    return (m.group(1) if m else brut).strip()


def _adresse(from_brut: str) -> str:
    m = re.search(r"<([^>]+)>", from_brut or "")
    if m:
        return m.group(1).lower()
    m = re.search(r"[\w.+-]+@[\w.-]+", from_brut or "")
    return m.group(0).lower() if m else ""


def _extrait(texte: str, taille: int = 160) -> str:
    """Première ligne utile du corps, nettoyée, pour l'aperçu du panneau."""
    if not texte:
        return ""
    t = re.sub(r"<[^>]+>", " ", texte)              # HTML grossier
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[\r\n\t]+", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t[:taille] + ("…" if len(t) > taille else "")


# ---------------------------------------------------------------------------
# Classement
# ---------------------------------------------------------------------------
def classify(mail: dict) -> dict:
    """Range un mail en perso / notif / pub et dit POURQUOI.

    Renvoie {categorie, motif, supprimable}. `supprimable` est le seul champ
    que le tri regarde : il n'est vrai que pour une publicité avérée qui ne
    ressemble en rien à un mail transactionnel.
    """
    sujet = mail.get("sujet") or ""
    expediteur = mail.get("de") or ""
    adresse = mail.get("adresse") or ""
    extrait = mail.get("extrait") or ""
    desabo = bool(mail.get("desabonnement"))
    bulk = (mail.get("precedence") or "").lower() in ("bulk", "list", "junk")

    texte = f"{sujet} {extrait}"
    promo = bool(_SUJETS_PUB.search(sujet))

    # 1. Notification de service (GitHub, connexion, mention...) : elle porte
    #    presque toujours un List-Unsubscribe, il ne faut donc surtout pas la
    #    traiter comme une publicité. On range, on ne supprime jamais.
    if _NOTIFICATION.search(texte) or _NOTIFICATION.search(adresse):
        return {"categorie": "notif", "motif": "notification de service",
                "supprimable": False}

    # 2. Transactionnel. Un signal FORT protège inconditionnellement ; un signal
    #    FAIBLE cède devant un objet clairement promotionnel — sans quoi
    #    « ta commande te manque ? -10 € » se ferait passer pour une facture.
    if _TRANSACTIONNEL_FORT.search(texte):
        return {"categorie": "notif", "motif": "transactional message (keep)",
                "supprimable": False}
    if _TRANSACTIONNEL_FAIBLE.search(texte) and not promo:
        return {"categorie": "notif", "motif": "account activity (keep)",
                "supprimable": False}

    # 3. Publicité : le lien de désabonnement est le marqueur normalisé de
    #    l'envoi de masse. Gratuit, instantané, sans appel au modèle.
    if desabo or bulk:
        motif = "unsubscribe link" if desabo else "bulk mailing (Precedence: bulk)"
        if promo:
            motif += " + objet promotionnel"
        return {"categorie": "pub", "motif": motif, "supprimable": True}

    # 4. Publicité sans en-tête propre : il faut deux indices concordants.
    indices = []
    if _EXPEDITEURS_PUB.search(adresse) or _EXPEDITEURS_PUB.search(expediteur):
        indices.append("automated sender address")
    if promo:
        indices.append("objet promotionnel")
    if len(indices) >= 2:
        return {"categorie": "pub", "motif": " + ".join(indices), "supprimable": True}

    # 5. Un seul indice : on range en notification, on ne supprime pas.
    if indices:
        return {"categorie": "notif", "motif": indices[0], "supprimable": False}

    # 6. Le reste : une vraie personne écrit.
    return {"categorie": "perso", "motif": "conversation", "supprimable": False}


# ---------------------------------------------------------------------------
# IMAP
# ---------------------------------------------------------------------------
def comptes(indice: str = ""):
    """Toutes les boîtes configurées, dans l'ordre des variables d'environnement.

      principal  : NOVA_EMAIL_ADDRESS  + NOVA_EMAIL_PASSWORD
      secondaire : NOVA_EMAIL2_ADDRESS + NOVA_EMAIL2_PASSWORD
      (et NOVA_EMAIL3_… si tu en ajoutes une troisième)

    `indice` filtre sur l'adresse ou le domaine (« gmail », « laposte »). Sans
    indice, TOUTES les boîtes sont renvoyées : le compte rendu les fusionne.
    """
    trouves = []
    for rang, suffixe in enumerate(("", "2", "3")):
        addr = os.environ.get(f"NOVA_EMAIL{suffixe}_ADDRESS", "")
        pwd = os.environ.get(f"NOVA_EMAIL{suffixe}_PASSWORD", "")
        if not addr or not pwd:
            continue
        if indice and indice.lower() not in addr.lower():
            continue
        domaine = addr.split("@")[-1].lower()
        hote = os.environ.get(f"NOVA_IMAP{suffixe}_HOST", _IMAP_HOSTS.get(domaine, ""))
        if hote:
            trouves.append({"rang": rang, "addr": addr, "pwd": pwd, "imap": hote})
    return trouves


def _connexion(conf):
    M = imaplib.IMAP4_SSL(conf["imap"])
    M.login(conf["addr"], conf["pwd"])
    return M


def _horodatage(mail):
    """Date du mail en secondes, pour trier des boîtes différentes ensemble."""
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(mail.get("date") or "").timestamp()
    except Exception:
        return 0.0


def trouver_dossier(M, genre: str = "corbeille"):
    """Nom réel du dossier Corbeille (ou Archive) sur CE serveur.

    Les noms varient : Trash, Corbeille, INBOX.Trash, [Gmail]/Corbeille… On
    cherche d'abord l'attribut spécial IMAP (\\Trash, \\Junk, \\Archive), qui est
    normalisé, puis on retombe sur les noms courants.
    """
    special = {"corbeille": "\\Trash", "archive": "\\Archive", "spam": "\\Junk"}[genre]
    noms = {"corbeille": ("trash", "corbeille", "deleted items", "éléments supprimés"),
            "archive": ("archive", "archives", "tous les messages"),
            "spam": ("spam", "junk", "courrier indésirable")}[genre]
    try:
        code, lignes = M.list()
    except Exception:
        return None
    if code != "OK":
        return None

    replis = []
    for ligne in lignes or []:
        texte = ligne.decode("utf-8", "replace") if isinstance(ligne, bytes) else str(ligne)
        m = re.match(r'\((?P<flags>[^)]*)\)\s+"[^"]*"\s+"?(?P<nom>[^"]+)"?\s*$', texte)
        if not m:
            continue
        flags, nom = m.group("flags"), m.group("nom").strip()
        if special.lower() in flags.lower():
            return nom                       # attribut normalisé : le plus sûr
        court = nom.split("/")[-1].split(".")[-1].lower()
        if court in noms or nom.lower() in noms:
            replis.append(nom)
    return replis[0] if replis else None


def fetch_recent(count: int = 15, indice_compte: str = "", non_lus_seulement: bool = False):
    """Derniers mails de TOUTES les boîtes configurées, sans les marquer comme lus.

    Les boîtes sont fusionnées et triées par date. Chaque mail porte :
      compte  l'adresse d'où il vient (affichée quand il y a plusieurs boîtes)
      cle     "<rang>:<uid>" — un UID seul serait ambigu entre deux serveurs,
              c'est cette clé que le panneau et le tri manipulent.

    BODY.PEEK est essentiel : un FETCH BODY classique poserait le drapeau \\Seen
    et Nova « lirait » ta boîte rien qu'en faisant un compte rendu.
    """
    boites = comptes(indice_compte)
    if not boites:
        raise RuntimeError(
            "No mailbox configured. Set NOVA_EMAIL_ADDRESS and "
            "NOVA_EMAIL_PASSWORD in your environment variables "
            "(and NOVA_EMAIL2_… for a second mailbox).")

    # Réparti sur les boîtes, avec un minimum décent pour chacune.
    par_boite = max(5, count // len(boites)) if len(boites) > 1 else count
    tous, adresses, soucis = [], [], []

    for conf in boites:
        try:
            tous.extend(_lire_une_boite(conf, par_boite, non_lus_seulement))
            adresses.append(conf["addr"])
        except Exception as e:
            log.info("[MAIL] Boîte %s illisible : %s", conf["addr"], e)
            soucis.append(f"{conf['addr']} ({e})")

    if not adresses and soucis:
        raise RuntimeError("; ".join(soucis))

    tous.sort(key=_horodatage, reverse=True)
    return tous[:count], " + ".join(adresses)


def _lire_une_boite(conf, count, non_lus_seulement):
    """Récupère les derniers mails d'UNE boîte, déjà classés."""
    M = _connexion(conf)
    try:
        M.select("INBOX")
        critere = "UNSEEN" if non_lus_seulement else "ALL"
        code, data = M.uid("search", None, critere)
        if code != "OK":
            return []
        uids = (data[0] or b"").split()[-max(1, min(count, 50)):]
        if not uids:
            return []

        mails = []
        for uid in reversed(uids):            # du plus récent au plus ancien
            code, morceaux = M.uid(
                "fetch", uid,
                "(FLAGS BODY.PEEK[HEADER.FIELDS "
                "(FROM SUBJECT DATE LIST-UNSUBSCRIBE PRECEDENCE AUTO-SUBMITTED)] "
                "BODY.PEEK[TEXT]<0.700>)")
            if code != "OK" or not morceaux:
                continue
            entetes, corps, flags = b"", b"", ""
            for bloc in morceaux:
                if isinstance(bloc, tuple):
                    marqueur = bloc[0].decode("utf-8", "replace")
                    if "HEADER" in marqueur:
                        entetes = bloc[1]
                    elif "TEXT" in marqueur:
                        corps = bloc[1]
                    if "FLAGS" in marqueur:
                        flags = marqueur
                elif isinstance(bloc, bytes) and b"FLAGS" in bloc:
                    flags = bloc.decode("utf-8", "replace")

            msg = email.message_from_bytes(entetes)
            mail = {
                "uid": uid.decode(),
                "cle": f"{conf['rang']}:{uid.decode()}",
                "compte": conf["addr"],
                "de": _nom_expediteur(msg.get("From", "")),
                "adresse": _adresse(msg.get("From", "")),
                "sujet": _decode(msg.get("Subject", "")) or "(sans objet)",
                "date": _decode(msg.get("Date", "")),
                "desabonnement": bool(msg.get("List-Unsubscribe")),
                "precedence": msg.get("Precedence", ""),
                "extrait": _extrait(corps.decode("utf-8", "replace") if corps else ""),
                "non_lu": "\\Seen" not in flags,
            }
            mail.update(classify(mail))
            mails.append(mail)
        return mails
    finally:
        try:
            M.logout()
        except Exception:
            pass


def move_to(cles, genre: str = "corbeille", indice_compte: str = ""):
    """Déplace des mails vers la Corbeille (ou l'Archive). Rien n'est effacé.

    `cles` sont des "<rang>:<uid>" : on les regroupe par boîte, car un UID n'a
    de sens que sur son propre serveur. Une session IMAP par boîte concernée.

    Séquence : COPY vers le dossier cible, puis \\Deleted + EXPUNGE sur la boîte
    de réception. Le mail quitte la boîte mais existe toujours dans la Corbeille.
    """
    par_boite = {}
    for cle in (cles or []):
        cle = str(cle).strip()
        if not cle:
            continue
        rang, _, uid = cle.partition(":")
        if not uid:                       # ancien format : boîte principale
            rang, uid = "0", rang
        par_boite.setdefault(rang, []).append(uid)
    if not par_boite:
        return 0, "No mail to move.", ""

    connues = {str(c["rang"]): c for c in comptes(indice_compte)}
    total, dossiers, erreurs = 0, [], []

    for rang, uids in par_boite.items():
        conf = connues.get(rang)
        if not conf:
            erreurs.append("unknown mailbox")
            continue
        M = _connexion(conf)
        try:
            M.select("INBOX")
            cible = trouver_dossier(M, genre)
            if not cible:
                erreurs.append(f"no {genre} folder on {conf['addr']}")
                continue
            jeu = ",".join(uids)
            code, _ = M.uid("copy", jeu, f'"{cible}"')
            if code != "OK":
                erreurs.append(f"copy refused on {conf['addr']}")
                continue
            M.uid("store", jeu, "+FLAGS", "(\\Deleted)")
            M.expunge()               # retire de INBOX ; la copie reste dans la cible
            total += len(uids)
            dossiers.append(cible)
        except Exception as e:
            erreurs.append(f"{conf['addr']} : {e}")
        finally:
            try:
                M.logout()
            except Exception:
                pass

    if not total:
        return 0, ("Nothing was moved — " + "; ".join(erreurs)), ""
    souci = f" (souci : {' ; '.join(erreurs)})" if erreurs else ""
    return total, souci, ", ".join(sorted(set(dossiers)))


def resume(mails):
    """Compteurs pour l'en-tête du panneau."""
    return {
        "total": len(mails),
        "perso": sum(1 for m in mails if m["categorie"] == "perso"),
        "notif": sum(1 for m in mails if m["categorie"] == "notif"),
        "pub": sum(1 for m in mails if m["categorie"] == "pub"),
        "supprimables": sum(1 for m in mails if m.get("supprimable")),
        "non_lus": sum(1 for m in mails if m.get("non_lu")),
    }
