"""
Plugins INFORMATION & WEB (catégorie C) :
  wikipedia, translate, define, convert_units, news, stock_crypto,
  summarize_url, transit.
APIs gratuites sans clé. Imports réseau paresseux (dans run) pour un chargement sûr.
"""

import re
import urllib.parse

from core.tools.plugin_api import Tool, make_schema

_UA = {"User-Agent": "Nova-Assistant/1.0"}


def _wikipedia(args, ctx):
    q = (args.get("query") or "").strip()
    if not q:
        return "What do you want to know about?"
    import requests
    try:
        title = urllib.parse.quote(q.replace(" ", "_"))
        r = requests.get(f"https://fr.wikipedia.org/api/rest_v1/page/summary/{title}",
                         headers=_UA, timeout=8)
        if r.status_code != 200:
            return f"I couldn't find a Wikipedia article on '{q}'."
        extract = (r.json().get("extract") or "").strip()
        return extract[:700] if extract else f"No summary for '{q}'."
    except Exception as e:
        return f"Wikipedia error: {e}"


def _translate(args, ctx):
    text = (args.get("text") or "").strip()
    if not text:
        return "What text should I translate?"
    to = (args.get("to") or "en").strip().lower()[:2]
    src = (args.get("from") or "fr").strip().lower()[:2]
    import requests
    try:
        r = requests.get("https://api.mymemory.translated.net/get",
                         params={"q": text, "langpair": f"{src}|{to}"},
                         headers=_UA, timeout=8)
        if r.status_code != 200:
            return "The translation failed."
        return r.json().get("responseData", {}).get("translatedText") or "Traduction indisponible."
    except Exception as e:
        return f"Translation error: {e}"


def _define(args, ctx):
    word = (args.get("word") or "").strip()
    if not word:
        return "Which word should I define?"
    import requests
    try:
        r = requests.get(f"https://api.dictionaryapi.dev/api/v2/entries/fr/{urllib.parse.quote(word)}",
                         headers=_UA, timeout=8)
        if r.status_code != 200:
            return f"I have no definition for '{word}'."
        data = r.json()
        for entry in data:
            for m in entry.get("meanings", []):
                defs = m.get("definitions", [])
                if defs:
                    return f"{word} : {defs[0].get('definition', '')}"
        return f"No definition found for '{word}'."
    except Exception as e:
        return f"Definition error: {e}"


_UNITS = {  # -> facteur vers l'unité de base de la famille
    "km": ("dist", 1000.0), "m": ("dist", 1.0), "cm": ("dist", 0.01),
    "mile": ("dist", 1609.34), "miles": ("dist", 1609.34), "mi": ("dist", 1609.34),
    "ft": ("dist", 0.3048), "pied": ("dist", 0.3048), "pieds": ("dist", 0.3048),
    "kg": ("mass", 1000.0), "g": ("mass", 1.0), "lb": ("mass", 453.592),
    "livre": ("mass", 453.592), "livres": ("mass", 453.592), "oz": ("mass", 28.3495),
}


def _convert_units(args, ctx):
    try:
        value = float(str(args.get("value")).replace(",", "."))
    except Exception:
        return "Give me a number to convert."
    u_from = (args.get("from") or "").strip().lower()
    u_to = (args.get("to") or "").strip().lower()
    # Températures
    if u_from in ("c", "celsius", "°c") and u_to in ("f", "fahrenheit", "°f"):
        return f"{value}°C = {value * 9 / 5 + 32:.1f}°F."
    if u_from in ("f", "fahrenheit", "°f") and u_to in ("c", "celsius", "°c"):
        return f"{value}°F = {(value - 32) * 5 / 9:.1f}°C."
    # Unités physiques
    if u_from in _UNITS and u_to in _UNITS:
        fam1, f1 = _UNITS[u_from]
        fam2, f2 = _UNITS[u_to]
        if fam1 == fam2:
            return f"{value} {u_from} = {value * f1 / f2:.3g} {u_to}."
        return "Those units aren't the same kind."
    # Devises (codes ISO 3 lettres) via frankfurter.app
    if len(u_from) == 3 and len(u_to) == 3:
        import requests
        try:
            r = requests.get("https://api.frankfurter.app/latest",
                             params={"amount": value, "from": u_from.upper(), "to": u_to.upper()},
                             headers=_UA, timeout=8)
            if r.status_code == 200:
                rate = r.json().get("rates", {}).get(u_to.upper())
                if rate is not None:
                    return f"{value} {u_from.upper()} = {rate:.2f} {u_to.upper()}."
        except Exception:
            pass
        return "Conversion de devise indisponible."
    return "I don't know how to convert those units."


def _news(args, ctx):
    import requests
    feeds = ["https://www.franceinfo.fr/titres.rss",
             "https://www.lemonde.fr/rss/une.xml"]
    for url in feeds:
        try:
            r = requests.get(url, headers=_UA, timeout=8)
            if r.status_code != 200:
                continue
            titles = re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", r.text, re.DOTALL)
            titles = [t.strip() for t in titles if t.strip()]
            titles = titles[1:6] if len(titles) > 1 else titles[:5]  # saute le titre du flux
            if titles:
                return "Top story: " + " ; ".join(titles) + "."
        except Exception:
            continue
    return "I couldn't fetch the news."


_CRYPTO = {"bitcoin": "bitcoin", "btc": "bitcoin", "ethereum": "ethereum", "eth": "ethereum",
           "solana": "solana", "sol": "solana", "cardano": "cardano", "dogecoin": "dogecoin",
           "doge": "dogecoin", "bnb": "binancecoin", "ripple": "ripple", "xrp": "ripple"}


def _stock_crypto(args, ctx):
    sym = (args.get("symbol") or "").strip().lower()
    if not sym:
        return "Which asset, crypto or a stock?"
    import requests
    if sym in _CRYPTO:
        try:
            r = requests.get("https://api.coingecko.com/api/v3/simple/price",
                             params={"ids": _CRYPTO[sym], "vs_currencies": "eur"},
                             headers=_UA, timeout=8)
            price = r.json().get(_CRYPTO[sym], {}).get("eur")
            if price is not None:
                return f"{sym.capitalize()} : {price} euros."
        except Exception:
            pass
        return "Cours crypto indisponible."
    # Action : stooq (CSV, sans clé)
    try:
        r = requests.get(f"https://stooq.com/q/l/?s={urllib.parse.quote(sym)}&f=sd2t2ohlcv&h&e=csv",
                         headers=_UA, timeout=8)
        rows = r.text.strip().splitlines()
        if len(rows) >= 2:
            cols = rows[1].split(",")
            if len(cols) >= 7 and cols[6] not in ("N/D", ""):
                return f"{sym.upper()} : {cols[6]} (dernier cours)."
    except Exception:
        pass
    return f"I couldn't find a price for '{sym}'."


def _summarize_url(args, ctx):
    url = (args.get("url") or "").strip()
    if not url:
        return "Give me the address to summarise."
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    from core.tools import web_tool
    text = web_tool._fetch_readable_text(url, max_chars=4000)
    if not text:
        return f"I couldn't read the contents of {url}."
    return (f"Contents of {url} (summarise aloud, in English, briefly):\n{text}")


def _transit(args, ctx):
    depart = (args.get("from") or "").strip()
    arrivee = (args.get("to") or "").strip()
    if not arrivee:
        return "What's the destination?"
    import webbrowser
    o = urllib.parse.quote(depart)
    d = urllib.parse.quote(arrivee)
    try:
        webbrowser.open(f"https://www.google.com/maps/dir/{o}/{d}")
        return f"Opened directions to {arrivee}."
    except Exception as e:
        return f"Directions error: {e}"


TOOLS = [
    Tool("wikipedia", make_schema(
        "wikipedia", "Donne un résumé Wikipédia sur un sujet.",
        {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}),
        _wikipedia),
    Tool("translate", make_schema(
        "translate", "Traduit un texte. 'to' = code langue cible (en, es, de...). 'from' optionnel.",
        {"type": "object", "properties": {
            "text": {"type": "string"}, "to": {"type": "string"}, "from": {"type": "string"}},
         "required": ["text", "to"]}),
        _translate),
    Tool("define", make_schema(
        "define", "Donne la définition d'un mot français.",
        {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]}),
        _define),
    Tool("convert_units", make_schema(
        "convert_units", "Convertit des unités (km/mile, kg/lb, °C/°F) ou des devises (EUR/USD...).",
        {"type": "object", "properties": {
            "value": {"type": "number"}, "from": {"type": "string"}, "to": {"type": "string"}},
         "required": ["value", "from", "to"]}),
        _convert_units),
    Tool("news", make_schema("news", "Donne les titres d'actualité du moment."), _news),
    Tool("stock_crypto", make_schema(
        "stock_crypto", "Donne le cours d'une crypto (bitcoin, ethereum...) ou d'une action (symbole).",
        {"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]}),
        _stock_crypto),
    Tool("summarize_url", make_schema(
        "summarize_url", "Résume la page web d'une adresse (URL) donnée.",
        {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}),
        _summarize_url),
    Tool("transit", make_schema(
        "transit", "Ouvre un itinéraire / trajet entre deux lieux dans Google Maps.",
        {"type": "object", "properties": {
            "from": {"type": "string"}, "to": {"type": "string"}}, "required": ["to"]}),
        _transit),
]
