"""
Outil : answer_from_web — vraie reponse a partir du web.

Contrairement a web_search (qui ouvre le navigateur pour que TU navigues),
answer_from_web recupere le CONTENU de la meilleure page et le renvoie au LLM,
qui rédige alors une reponse orale. Pas d'ouverture de navigateur.

100% best-effort, sans cle API (DuckDuckGo). Renvoie un message clair si rien.
"""

import re
import html


def _top_result_url(query: str):
    """Recupere l'URL du 1er resultat DuckDuckGo (ou None)."""
    import requests as _req
    import urllib.parse
    try:
        r = _req.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                                    "Chrome/124.0.0.0 Safari/537.36")},
            timeout=8,
        )
        if r.status_code != 200:
            return None
        m = re.search(r'class="result__a"[^>]*href="([^"]+)"', r.text)
        if not m:
            return None
        href = html.unescape(m.group(1))
        # DuckDuckGo enrobe parfois le lien dans un redirect uddg=
        parsed = urllib.parse.urlparse(href)
        qs = urllib.parse.parse_qs(parsed.query)
        if "uddg" in qs:
            return qs["uddg"][0]
        return href
    except Exception:
        return None


def _fetch_readable_text(url: str, max_chars: int = 4000):
    """Telecharge une page et en extrait un texte lisible (best-effort)."""
    import requests as _req
    try:
        r = _req.get(url, timeout=10,
                     headers={"User-Agent": "Mozilla/5.0 (Nova assistant)"})
        if r.status_code != 200:
            return ""
        h = r.text
        # Retire scripts/styles puis toutes les balises
        h = re.sub(r"<(script|style|nav|footer|header)[^>]*>.*?</\1>", " ", h,
                   flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", h)
        text = html.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:max_chars]
    except Exception:
        return ""


def answer_from_web(query: str) -> str:
    """Cherche, ouvre la meilleure page en arriere-plan et renvoie son texte au LLM."""
    if not query:
        return "No question given."
    url = _top_result_url(query)
    if not url:
        return "I couldn't find anything usable on the web."
    text = _fetch_readable_text(url)
    if not text:
        return f"I found a page ({url}) but couldn't read its contents."
    return (f"Contenu recupere depuis {url} (a resumer/repondre a l'oral, "
            f"en francais, brievement) :\n{text}")
