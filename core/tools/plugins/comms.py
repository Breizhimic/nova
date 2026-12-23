"""
Plugins COMMUNICATION & AGENDA (catégorie D) :
  send_email, read_emails, calendar_add, calendar_read, send_message.

E-mail : identifiants lus dans les VARIABLES D'ENVIRONNEMENT (jamais dans un
fichier) — NOVA_EMAIL_ADDRESS + NOVA_EMAIL_PASSWORD (mot de passe d'application).
Agenda : local (Notes Nova/nova_agenda.json), aucun compte requis.
Discord : NOVA_DISCORD_WEBHOOK.
"""

import os
import datetime

from core.tools.plugin_api import Tool, make_schema
from core.tools.plugins import _store

# domaine -> (smtp_host, smtp_port_ssl, imap_host)
_PROVIDERS = {
    "laposte.net": ("smtp.laposte.net", 465, "imap.laposte.net"),
    "gmail.com": ("smtp.gmail.com", 465, "imap.gmail.com"),
    "outlook.com": ("smtp-mail.outlook.com", 465, "outlook.office365.com"),
    "hotmail.com": ("smtp-mail.outlook.com", 465, "outlook.office365.com"),
    "yahoo.com": ("smtp.mail.yahoo.com", 465, "imap.mail.yahoo.com"),
    "orange.fr": ("smtp.orange.fr", 465, "imap.orange.fr"),
    "free.fr": ("smtp.free.fr", 465, "imap.free.fr"),
}


def _accounts():
    """Comptes e-mail configurés via variables d'environnement :
      - principal  : NOVA_EMAIL_ADDRESS  + NOVA_EMAIL_PASSWORD
      - secondaire : NOVA_EMAIL2_ADDRESS + NOVA_EMAIL2_PASSWORD
    (SMTP/IMAP auto-détectés depuis le domaine, ou NOVA_SMTP[2]_HOST...)."""
    accts = []
    for suf in ("", "2"):
        addr = os.environ.get(f"NOVA_EMAIL{suf}_ADDRESS", "")
        pwd = os.environ.get(f"NOVA_EMAIL{suf}_PASSWORD", "")
        if not addr or not pwd:
            continue
        domain = addr.split("@")[-1].lower()
        smtp, port, imap = _PROVIDERS.get(domain, ("", 465, ""))
        accts.append({
            "addr": addr, "pwd": pwd,
            "smtp": os.environ.get(f"NOVA_SMTP{suf}_HOST", smtp),
            "port": int(os.environ.get(f"NOVA_SMTP{suf}_PORT", port)),
            "imap": os.environ.get(f"NOVA_IMAP{suf}_HOST", imap),
        })
    return accts


def _pick_account(hint):
    """Choisit le compte selon un indice ('gmail', 'laposte' ou l'adresse) ;
    sinon le principal."""
    accts = _accounts()
    if not accts:
        return None
    h = (hint or "").strip().lower()
    if h:
        for a in accts:
            if h in a["addr"].lower():
                return a
    return accts[0]


def _resolve_recipient(to):
    if "@" in to:
        return to
    contacts = _store.load("nova_contacts.json", {})
    c = contacts.get(to.strip().lower())
    return c.get("email") if c and c.get("email") else None


def _send_email(args, ctx):
    conf = _pick_account(args.get("account"))
    if not conf or not conf["smtp"]:
        return ("Email isn't configured. Set NOVA_EMAIL_ADDRESS and "
                "NOVA_EMAIL_PASSWORD (an app password) in your environment variables.")
    to = _resolve_recipient((args.get("to") or "").strip())
    if not to:
        return "Destinataire introuvable (donne une adresse ou un contact connu)."
    subject = args.get("subject") or "(sans objet)"
    body = args.get("body") or ""
    try:
        import smtplib
        import ssl
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["From"] = conf["addr"]
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP_SSL(conf["smtp"], conf["port"], context=ssl.create_default_context()) as s:
            s.login(conf["addr"], conf["pwd"])
            s.send_message(msg)
        return f"Email sent to {to}."
    except Exception as e:
        return f"Send failed: {e}"


def _read_emails(args, ctx):
    conf = _pick_account(args.get("account"))
    if not conf or not conf["imap"]:
        return ("Reading email isn't configured (NOVA_EMAIL_ADDRESS / "
                "NOVA_EMAIL_PASSWORD, plus NOVA_IMAP_HOST if needed).")
    try:
        count = max(1, min(int(args.get("count", 5)), 10))
    except Exception:
        count = 5
    try:
        import imaplib
        import email
        from email.header import decode_header

        def _dec(v):
            out = ""
            for txt, enc in decode_header(v or ""):
                out += txt.decode(enc or "utf-8", "replace") if isinstance(txt, bytes) else txt
            return out

        M = imaplib.IMAP4_SSL(conf["imap"])
        M.login(conf["addr"], conf["pwd"])
        M.select("INBOX", readonly=True)
        _typ, data = M.search(None, "ALL")
        ids = data[0].split()[-count:]
        res = []
        for i in reversed(ids):
            # PEEK : un FETCH BODY simple marque le mail comme LU sur le serveur.
            _t, d = M.fetch(i, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
            msg = email.message_from_bytes(d[0][1])
            res.append(f"de {_dec(msg.get('From'))[:40]} : {_dec(msg.get('Subject'))[:60]}")
        M.logout()
        if not res:
            return "No emails to show."
        return "Derniers e-mails :\n" + "\n".join(res)
    except Exception as e:
        return f"Read error: {e}"


def _calendar_add(args, ctx):
    titre = (args.get("title") or "").strip()
    date = (args.get("date") or "").strip()
    if not titre or not date:
        return "Il me faut un titre et une date (AAAA-MM-JJ)."
    events = _store.load("nova_agenda.json", [])
    events.append({"titre": titre, "date": date, "heure": (args.get("time") or "").strip()})
    events.sort(key=lambda e: (e.get("date", ""), e.get("heure", "")))
    _store.save("nova_agenda.json", events)
    quand = f"le {date}" + (f" at {args.get('time')}" if args.get("time") else "")
    return f"Noted: '{titre}' {quand}."


def _calendar_read(args, ctx):
    events = _store.load("nova_agenda.json", [])
    if not events:
        return "Your calendar is empty."
    date = (args.get("date") or "").strip()
    if not date:
        today = datetime.date.today().isoformat()
        events = [e for e in events if e.get("date", "") >= today][:8]
        intro = "Coming up: "
    else:
        events = [e for e in events if str(e.get("date", "")).startswith(date)]
        intro = f"On {date}: "
    if not events:
        return "Nothing scheduled for that period."
    return intro + " ; ".join(
        f"{e.get('date', '')} {e.get('heure', '')} {e['titre']}".strip() for e in events) + "."


def _send_message(args, ctx):
    text = (args.get("text") or "").strip()
    if not text:
        return "What message should I send?"
    hook = os.environ.get("NOVA_DISCORD_WEBHOOK", "")
    if not hook:
        return "No webhook configured. Set NOVA_DISCORD_WEBHOOK."
    try:
        import requests
        r = requests.post(hook, json={"content": text}, timeout=8)
        return "Message sent." if r.status_code < 300 else f"Failed (HTTP {r.status_code})."
    except Exception as e:
        return f"Send error: {e}"


TOOLS = [
    Tool("send_email", make_schema(
        "send_email", "Envoie un e-mail. 'to' = adresse ou nom de contact. 'account' = 'gmail'/'laposte' si plusieurs comptes.",
        {"type": "object", "properties": {
            "to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
            "account": {"type": "string"}},
         "required": ["to", "body"]}),
        _send_email, destructive=True),
    Tool("read_emails", make_schema(
        "read_emails", "Lit les derniers e-mails (expéditeur + objet). 'account' = 'gmail'/'laposte' si plusieurs.",
        {"type": "object", "properties": {
            "count": {"type": "integer"}, "account": {"type": "string"}}}),
        _read_emails),
    Tool("calendar_add", make_schema(
        "calendar_add", "Ajoute un événement à l'agenda local. date au format AAAA-MM-JJ.",
        {"type": "object", "properties": {
            "title": {"type": "string"}, "date": {"type": "string"}, "time": {"type": "string"}},
         "required": ["title", "date"]}),
        _calendar_add),
    Tool("calendar_read", make_schema(
        "calendar_read", "Lit l'agenda (à venir, ou pour une date AAAA-MM-JJ donnée).",
        {"type": "object", "properties": {"date": {"type": "string"}}}),
        _calendar_read),
    Tool("send_message", make_schema(
        "send_message", "Envoie un message sur Discord (via webhook configuré).",
        {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}),
        _send_message, destructive=True),  # message envoye a des tiers : confirmation comme send_email
]
