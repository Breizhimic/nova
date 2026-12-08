"""
Plugins PERSONNEL & FUN (catégorie G) :
  daily_briefing, preference, contact, random_pick, joke_quote_fact, stopwatch.
Tout est local (JSON dans « Notes Nova ») ou hors-ligne : aucune clé requise.
"""

import time
import random

from core.tools.plugin_api import Tool, make_schema
from core.tools.plugins import _store


# ---------------------------------------------------------------- Préférences
def _preference(args, ctx):
    action = (args.get("action") or "get").strip().lower()
    key = (args.get("key") or "").strip().lower()
    prefs = _store.load("nova_preferences.json", {})
    if action == "list":
        if not prefs:
            return "You have no preferences saved."
        return "Your preferences: " + " ; ".join(f"{k} = {v}" for k, v in prefs.items()) + "."
    if action == "set":
        if not key or args.get("value") in (None, ""):
            return "Give me the preference and its value (e.g. weather city = Rennes)."
        prefs[key] = args.get("value")
        _store.save("nova_preferences.json", prefs)
        return f"Noted: {key} = {args.get('value')}."
    # get
    if key in prefs:
        return f"{key} : {prefs[key]}."
    return f"I have no preference set for '{key}'."


# ------------------------------------------------------------------- Contacts
def _contact(args, ctx):
    action = (args.get("action") or "get").strip().lower()
    name = (args.get("name") or "").strip()
    contacts = _store.load("nova_contacts.json", {})
    if action == "list":
        return ("Tes contacts : " + ", ".join(contacts.keys()) + ".") if contacts else "No contacts saved."
    if action == "add":
        if not name:
            return "What's the contact's name?"
        contacts[name.lower()] = {"name": name, "email": args.get("email", ""),
                                  "phone": args.get("phone", "")}
        _store.save("nova_contacts.json", contacts)
        return f"Contact '{name}' saved."
    c = contacts.get(name.lower())
    if not c:
        return f"I can't find a contact named '{name}'."
    bits = [c.get("email"), c.get("phone")]
    return f"{c['name']} : " + ", ".join(b for b in bits if b) + "."


# ---------------------------------------------------------------- Tirage / dé
def _random_pick(args, ctx):
    raw = args.get("options") or ""
    opts = [o.strip() for o in raw.replace(";", ",").split(",") if o.strip()]
    if len(opts) < 2:
        return "Give me at least two options, separated by commas."
    return f"I pick: {random.choice(opts)}."


# ----------------------------------------------------------- Blague / citation
_JOKES = [
    "Why do scuba divers always fall backwards off the boat? Because if they fell forwards, they'd still be in the boat.",
    "Why was the electrician always calm? He knew how to conduct himself.",
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "Why did the coffee call the police? It got mugged.",
]
_QUOTES = [
    "Simplicity is the ultimate sophistication. — Leonardo da Vinci",
    "The best way to predict the future is to create it. — Peter Drucker",
    "What does not kill us makes us stronger. — Nietzsche",
]
_FACTS = [
    "Honey never spoils. Jars still edible have been found in Egyptian tombs.",
    "A day on Venus lasts longer than a year on Venus.",
    "Octopuses have three hearts and blue blood.",
]


def _joke_quote_fact(args, ctx):
    kind = (args.get("kind") or "joke").strip().lower()
    if kind in ("quote", "citation"):
        return random.choice(_QUOTES)
    if kind in ("fact", "fait", "anecdote"):
        return random.choice(_FACTS)
    return random.choice(_JOKES)


# ------------------------------------------------------------------ Chronomètre
_CHRONO = {"start": None}


def _stopwatch(args, ctx):
    action = (args.get("action") or "").strip().lower()
    if action in ("start", "démarre", "demarre", "go"):
        _CHRONO["start"] = time.time()
        return "Stopwatch started."
    if action in ("stop", "arrête", "arrete", "read", "temps"):
        if _CHRONO["start"] is None:
            return "No stopwatch running."
        elapsed = int(time.time() - _CHRONO["start"])
        if action in ("stop", "arrête", "arrete"):
            _CHRONO["start"] = None
        m, s = divmod(elapsed, 60)
        return (f"{m} minute(s) et {s} seconde(s)." if m else f"{s} seconde(s).")
    return "Say start the stopwatch, or stop the stopwatch."


# ------------------------------------------------------------ Résumé de journée
def _daily_briefing(args, ctx):
    from core.tools import _builtin_impl as impl, system_tool
    from core.tools import todo_tool
    parts = []
    # Date/heure
    try:
        parts.append(impl._get_datetime())
    except Exception:
        pass
    # Météo (ville par défaut dans les préférences)
    prefs = _store.load("nova_preferences.json", {})
    ville = prefs.get("weather city") or prefs.get("ville météo") or prefs.get("ville") or ""
    try:
        parts.append(impl._get_weather(ville))
    except Exception:
        pass
    # Agenda du jour
    try:
        events = _store.load("nova_agenda.json", [])
        import datetime as _dt
        today = _dt.date.today().isoformat()
        todays = [e for e in events if str(e.get("date", "")).startswith(today)]
        if todays:
            parts.append("Aujourd'hui : " + " ; ".join(f"{e.get('heure', '')} {e['titre']}" for e in todays) + ".")
        else:
            parts.append("Nothing in your calendar today.")
    except Exception:
        pass
    # Tâches
    try:
        tasks = _store.load("nova_taches.json", None)
        if tasks is None:
            from core.tools import todo_tool as _tt
            parts.append(_tt.list_todos())
        elif tasks:
            parts.append(f"You have {len(tasks)} task(s) open.")
    except Exception:
        pass
    # Batterie
    try:
        parts.append(system_tool.system_status())
    except Exception:
        pass
    return " ".join(p for p in parts if p) or "I couldn't put your summary together."


TOOLS = [
    Tool("daily_briefing", make_schema(
        "daily_briefing",
        "Résume la journée : date, météo, agenda du jour, tâches et batterie. Pour 'résume ma journée', 'briefing'."),
        _daily_briefing),
    Tool("preference", make_schema(
        "preference",
        "Gère les préférences de l'utilisateur (ex: ville météo par défaut). action=set/get/list.",
        {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["set", "get", "list"]},
            "key": {"type": "string", "description": "Nom de la préférence, ex: 'ville météo'"},
            "value": {"type": "string", "description": "Valeur (pour set)"}},
         "required": ["action"]}),
        _preference),
    Tool("contact", make_schema(
        "contact",
        "Carnet de contacts local. action=add/get/list. Utilisé pour retrouver un email/téléphone.",
        {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["add", "get", "list"]},
            "name": {"type": "string"},
            "email": {"type": "string"},
            "phone": {"type": "string"}},
         "required": ["action"]}),
        _contact),
    Tool("random_pick", make_schema(
        "random_pick",
        "Choisit au hasard parmi des options. Pour 'choisis entre X et Y', 'tire au sort'.",
        {"type": "object", "properties": {
            "options": {"type": "string", "description": "Options séparées par des virgules"}},
         "required": ["options"]}),
        _random_pick),
    Tool("joke_quote_fact", make_schema(
        "joke_quote_fact",
        "Raconte une blague, une citation ou un fait. kind=joke/quote/fact.",
        {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["joke", "quote", "fact"]}}}),
        _joke_quote_fact),
    Tool("stopwatch", make_schema(
        "stopwatch",
        "Chronomètre : démarrer, arrêter, lire le temps. action=start/stop/read.",
        {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["start", "stop", "read"]}},
         "required": ["action"]}),
        _stopwatch),
]
