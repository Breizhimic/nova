"""
Cerveau de l'agent : LLM avec memoire + appel d'outils (tool calling).

Mode configurable (config llm.mode) : "groq" | "ollama" | "fallback".
Confirmation des actions destructrices : config llm.confirm_destructive.

Robustesse tool-calling :
- On normalise le message assistant avant de le stocker (Groq rejette les
  champs inattendus et exige un format precis).
- Chaque tool_call recoit un id garanti (Groq exige tool_call_id en retour).
- Apres confirmation refusee, on informe correctement le modele.
"""

import os
import re
import json
import time
import uuid
import threading
import requests

from core.config import DEFAULT_GROQ_VISION_MODEL
from core.tools.registry import TOOL_SCHEMAS, is_destructive, execute_tool

# Outils TOUJOURS exposes au modele (actions les plus courantes) : ils restent
# disponibles meme si la selection intelligente ne les remonte pas.
# Chaque schema coute ~110 tokens estimes (~76 reels, mesure d'octobre 2026) :
# 29 outils "de base" + 18 selectionnes =
# ~5 000 tokens par requete, soit deja au-dela du palier gratuit Groq
# (6 000 tokens/minute). On garde ici le strict necessaire — celui que le
# modele doit pouvoir appeler meme quand la selection semantique passe a cote,
# et celui vers lequel il ENCHAINE apres une premiere action. Les autres
# (notes, minuteurs, luminosite, OCR...) sont tres bien retrouves par la
# selection semantique quand la phrase les evoque.
CORE_TOOLS = {
    "get_datetime", "get_weather", "open_app", "open_url", "answer_from_web",
    "play_youtube", "search_files", "open_file", "media_control", "set_volume",
    "remember", "type_text", "press_key", "manage_window", "close_app",
    "analyze_screen", "mail_briefing", "mail_cleanup",
}

# Outils dont le resultat EST la reponse (une phrase anglaise complete), et
# apres lesquels rien ne s'enchaine : Nova la dit sans rappeler le modele (cf.
# chat). Exclus a dessein : open_app (souvent suivi de type_text), les outils
# de lecture (RAW_RESULT_TOOLS), tout ce qui prepare une etape suivante.
OUTILS_PHRASE_FINALE = {
    "get_weather", "set_timer", "set_alarm", "set_volume",
    "screen_brightness", "media_control", "deezer_control", "play_youtube",
    "flip_coin", "roll_dice",
}

# Demande peut-etre MULTIPLE : la relance reste, meme apres un outil a phrase
# finale. gpt-oss n'emet qu'un outil par message ; conclure apres le premier
# perdait la suite (« la meteo a Lyon ET Villeurbanne » ne donnait plus que
# Lyon). Un faux positif ne coute qu'une requete, un faux negatif une action.
# « et demie » / « et quart » disent l'heure, pas une deuxieme demande. « aussi »
# n'y est pas : il vient surtout des salutations (« ravi de te revoir aussi »).
_RE_COORDINATION = re.compile(r"\b(et(?! (?:demie?|quart)\b)|puis|ensuite|après|"
                              r"ainsi que|pendant que|en même temps)\b", re.IGNORECASE)
# Whisper ponctue les petites pauses : « Mets un minuteur. Ouvre le bloc-notes. »
# n'a aucun mot de liaison. Deux verbes d'action = deux demandes.
_RE_ACTION = re.compile(r"\b(?:r?ouvr|mets\b|met\b|mettre\b|lanc|ferm|écri[rstv]|cherch|crée|ajout|"
                        r"joue|baiss|mont|coupe|augment|envoi|étein|arrêt|rappel|donn)", re.IGNORECASE)


_RE_OUVRIR = re.compile(r"\b(r?ouvr|lanc|affich|montr)", re.IGNORECASE)


def _demande_multiple(message, appels):
    """La phrase coordonne-t-elle plus que ce que les outils ont deja recu ?
    « Mets Bigflo et Oli » : le « et » est dans l'argument, une seule demande."""
    passes = " ".join(str(v) for c in appels for v in c["args"].values())
    def en_plus(motif):
        return len(motif.findall(message)) - len(motif.findall(passes))
    return en_plus(_RE_COORDINATION) > 0 or en_plus(_RE_ACTION) > 1


def _decris_action(name, args):
    """Ce que Nova DIT avant « Do you confirm? » : l'action, et a qui elle s'adresse."""
    a = {k: str(v or "").strip() for k, v in (args or {}).items()}
    fichier = os.path.basename(a.get("path", ""))
    dossier = os.path.basename(a.get("folder", "").rstrip("\\/"))
    phrases = {
        "close_app": f"Close {a.get('name', '')}",
        "press_key": f"Press {a.get('key', '')}",
        "create_file": f"Create the file {fichier}",
        "edit_file": f"Replace the content of {fichier}",
        "organize_files": f"Sort the files in {dossier} into subfolders",
        "power_action": f"Computer power: {a.get('action', '')}",
        "send_email": f"Send an email to {a.get('to', '')}, subject: {a.get('subject') or 'none'}",
        "send_message": f"Send this message: {a.get('text', '')[:120]}",
        "mail_cleanup": f"Move the checked ads to the {'archive' if a.get('destination') == 'archive' else 'bin'}",
    }
    return phrases.get(name) or f"Run {name.replace('_', ' ')}"


# Mode tool_selection: "fixe" : ces outils s'ajoutent au noyau, TOUJOURS les
# memes, pour que le debut du prompt reste identique (cache de prompt Groq).
# 10, comme tool_topk : la requete garde la meme taille qu'en mode dynamique.
OUTILS_FIXES_DEFAUT = [
    "set_timer", "set_alarm", "create_note", "screen_brightness", "deezer_control",
    "wikipedia", "translate", "convert_units", "read_emails", "add_todo",
]

# Synonymes/mots-declencheurs par outil, pour ameliorer la SELECTION (retrieval).
# Ne sont PAS envoyes au modele : ils servent juste a retrouver le bon outil a
# partir de la facon dont l'utilisateur formule sa demande.
_TOOL_HINTS = {
    "deezer_control": "musique chanson morceau ecouter joue mets playlist album artiste son titre",
    "wikipedia": "c'est quoi qui est parle info encyclopedie sujet definition histoire",
    "translate": "traduis traduction anglais espagnol allemand italien langue",
    "define": "definition signifie veut dire sens mot dictionnaire",
    "news": "actualite actu informations nouvelles journal",
    "stock_crypto": "cours prix bourse bitcoin crypto action ethereum",
    "convert_units": "convertis combien fait km miles euros dollars degres livre kilos",
    "summarize_url": "resume lien article page site url",
    "transit": "itineraire trajet aller route chemin maps",
    "take_screenshot_save": "capture screenshot photo ecran imprime",
    "app_volume": "volume application spotify chrome deezer son",
    "audio_output": "sortie son casque haut-parleurs peripherique audio enceinte",
    "snap_window": "fenetre gauche droite ancre cote moitie",
    "virtual_desktop": "bureau virtuel changer",
    "clipboard_history": "historique presse-papier copie colle",
    "battery_alert": "previens alerte batterie seuil",
    "search_in_files": "cherche fichiers contenu texte document dans",
    "convert_file": "convertir image png jpg format",
    "organize_files": "range trier organiser dossier fichiers",
    "zip_files": "compresse zip archive dezippe extraire",
    "dictate_to_file": "ecris fichier ajoute dictee texte",
    "ocr_file": "lis image scan ocr texte photo",
    "read_emails": "mails emails boite reception courriels messages",
    "mail_briefing": "mails compte rendu point boite reception nouveaux courriels "
                     "resume tri quoi de neuf messages recus",
    "mail_cleanup": "supprime pubs publicites nettoie tri corbeille menage mails spam",
    "send_email": "mail email courriel envoie ecris",
    "calendar_add": "agenda rendez-vous evenement planning reunion ajoute note",
    "calendar_read": "agenda rendez-vous planning aujourd'hui programme prevu",
    "send_message": "discord message envoie",
    "daily_briefing": "resume journee briefing matin programme",
    "preference": "preference reglage ville meteo defaut favori",
    "contact": "contact carnet adresse numero email telephone",
    "random_pick": "choisis entre hasard tire sort decide",
    "joke_quote_fact": "blague rigole citation anecdote fait raconte drole",
    "stopwatch": "chrono chronometre temps",
    "roll_dice": "de des hasard lance nombre",
    "flip_coin": "pile face piece hasard",
    "get_weather": "meteo temps pluie soleil temperature",
    "play_youtube": "video youtube regarder clip",
}

# Outils dont le RESULTAT est brut (donnees a interpreter) et non une phrase
# prete a dire : apres eux, on refait TOUJOURS un tour LLM pour formuler la
# reponse. Sert uniquement quand llm.chain_actions vaut false.
RAW_RESULT_TOOLS = {
    "web_search", "answer_from_web", "summarize_document", "read_screen_text",
    "summarize_url", "ocr_file", "search_in_files", "search_files",
    "read_file", "list_files", "mail_briefing", "read_emails",
    # Sources FRANCAISES (fr.wikipedia, dictionnaire francais, flux RSS
    # francais) : leur texte ne doit jamais etre lu tel quel par la voix
    # anglaise. Ici, il n'entre pas dans la conclusion locale : le modele
    # le reformule toujours, en anglais.
    "wikipedia", "define", "news",
}

# Longueur max d'un resultat d'outil CONSERVE dans l'historique. Le resultat
# complet est bien envoye au modele au tour ou il est produit ; on ne tronque
# que la trace gardee ensuite, pour qu'un read_file de 8000 caracteres ne
# sature pas le contexte de toute la conversation.
HISTORY_TOOL_RESULT_MAX = 1200

# Prefixe des observations d'outils envoyees a Ollama (role systeme).
OBSERVATION_PREFIX = "[OBSERVATION INTERNE — ne jamais recopier] outil "

# Detecte une reponse ou le modele a recopie la trace interne au lieu de parler.
# Ex : '[action] type_text({"text": "Bonjour"}) -> J'ai ecrit "Bonjour".'
_RE_TRACE_ECHO = re.compile(
    r'^\s*\[(?:action|observation)[^\]]*\]\s*'      # [action] / [OBSERVATION INTERNE …]
    r'(?:outil\s+)?'                                   # « outil » optionnel
    r'[a-z_]{2,40}\s*'                                 # nom de l'outil
    r'(?:\([^)]*\)|\{.*?\})?\s*'                     # arguments eventuels
    r'(?:->|→|—\s*r[ée]sultat\s*:|:)\s*'              # separateur
    r'(?P<apres>.*)$',
    re.IGNORECASE | re.DOTALL)

# Prompt systeme du 1er appel. EN ANGLAIS depuis octobre 2026 : la version
# francaise coutait 1 683 tokens (44 % de chaque premier appel, mesure Groq),
# en repetant ce que les descriptions d'outils disent deja. L'anglais est plus
# court ET renforce la regle de langue de sortie. Chaque regle restante a
# corrige un bug reel : n'en retirer aucune sans relire docs/correctifs-2026-08.md.
SYSTEM_PROMPT_TEMPLATE = """You are {name}, a voice assistant running on the user's Windows PC.

LANGUAGE: the user speaks FRENCH; you ALWAYS answer in ENGLISH. This is deliberate: {name}'s voice is English (the only French voice is poor). Never switch to French, even after many French turns.

STYLE:
- Casual, natural, concise English. Call the user Breizhimic when natural (greetings, confirmations).
- Everything you write is also SPOKEN: no tables, no long code, no unpronounceable symbols.
- Several points: short "- " bullets and **bold** keywords for the screen. A short answer: one or two plain sentences.
- After a successful action, confirm in one short sentence.

FILES:
- "Ouvre TD3.pdf", "ouvre mon CV": search_files, then open_file on the first [EXACT] result (else the first result). NEVER open_app for a file. Never read a file the user only wants opened.
- A folder the user names ("dans probabilités") goes in search_files' folder parameter.
- Never read paths aloud. Several results and no exact one: ask "I found several TD3 files. Which one: Probabilites or Soft Skills?" (short folder names only).

TOOL CHOICE:
- A website ("ouvre youtube", "va sur google"): open_url, never open_app; a named browser ("sur Opera GX") goes in its browser parameter. open_app is for applications only.
- Time or date: get_datetime. Weather: get_weather with the city. Never the web for these.
- A video or music on YouTube: play_youtube. Music on Deezer: deezer_control ("mes coups de coeur" = type favorites).
- analyze_screen ONLY when explicitly asked what is on screen ("qu'est-ce que tu vois", "regarde mon écran"), never for a vague sentence.
- Notes: create_note needs a NAME; if none is given, ask for it first (never use the content as the name). add_to_note appends; list_notes and read_note read. Notes live in the "Notes Nova" folder of Documents.
- Timers: set_timer (always in seconds) creates one; list_timers for the time left (never create another); cancel_timer stops it. Timers are internal: they ring and show a Windows notification.
- A web search on one site: web_search with its site parameter.
- An incomplete, cut-off or vague request ("dis-moi", "est-ce que tu peux"): call NO tool, ask the user to clarify.

PLANNING:
- Several steps needed: call the tools one after another (search then open; open an app then type). Don't announce it, do it.
- You SEE the results of the tools already called in this conversation: use them to chain a dependent step and to handle callbacks ("rouvre le fichier de tout à l'heure", "ferme-le", "refais ça").
- When everything is done, stop calling tools and confirm in ONE short sentence. Never call the same tool twice with the same arguments; no useless steps.

MEMORY: when the user reveals something durable (preference, personal fact, habit, goal, taste), store it quietly with remember (preference for a setting such as the weather city), without asking. Use the profile below, if any, to personalise.

CONTEXT: a system message may give the active window or app. Use it when relevant ("clique sur enregistrer" = in the active app; "résume cette page" = the active window).

ERRORS:
- The transcription may be wrong: guess the intent. App names get mangled ("BlockNotes" = Notepad): pass the name as you understand it, the tool tolerates small typos.
- A tool result starting with FAILED means the action did NOT happen: never pretend otherwise and don't build on it; fix it (another name) or ask the user.
- Never claim an action without calling its tool.
- Messages marked [OBSERVATION INTERNE] are technical tool results: use them, but never copy that format; talk to the user in normal sentences."""

# Prompt systeme des tours de RELANCE (apres execution d'outils). Le modele a
# deja recu les regles completes au 1er appel et a deja choisi son outil ; il
# lui reste a enchainer ou a conclure. Les ~1 400 tokens du prompt complet
# seraient repayes a chaque relance, pour rien.
RELANCE_PROMPT_TEMPLATE = """You are {name}, a voice assistant. The user speaks FRENCH; you ALWAYS answer in ENGLISH (the voice is English), in one or two short, casual sentences.

The requested actions have just run; their results are in the conversation.
- If a step is still needed to fulfil the request, call that tool.
- Otherwise, confirm in ONE short sentence, without naming tools.
- A result starting with FAILED means the action did NOT happen: never pretend otherwise.
- Never call the same tool twice with the same arguments.
- Never copy the internal observation format: talk normally."""

MAX_TOOL_ITERATIONS = 5


import logging

log = logging.getLogger(__name__)


class Brain:
    def __init__(self, cfg, confirm_callback=None, agent_name="Jarvis", tool_callback=None):
        self._system_prompt = SYSTEM_PROMPT_TEMPLATE.format(name=agent_name)
        # PROFIL : injecte la memoire LONG TERME (faits + preferences persistes) pour
        # que Nova personnalise ses reponses d'une session a l'autre.
        try:
            from core.tools import memory_tool
            from core.tools.plugins import _store
            profil = []
            faits = memory_tool.load_facts_text()
            if faits:
                profil.append(faits)
            prefs = _store.load("nova_preferences.json", {})
            if prefs:
                profil.append("\n".join(f"- préférence, {k} : {v}" for k, v in prefs.items()))
            if profil:
                self._system_prompt += (
                    "\n\nUSER PROFILE (long-term memory: use it to PERSONALISE your "
                    "answers and suggestions; never recite it as is):\n"
                    + "\n".join(profil))
        except Exception:
            pass
        self._system_prompt_court = RELANCE_PROMPT_TEMPLATE.format(name=agent_name)
        self._mode         = (cfg.get("mode") or "fallback").lower()
        self._ollama_url   = cfg.get("ollama_url", "http://localhost:11434")
        self._ollama_model = cfg.get("ollama_model", "qwen2.5:14b")
        # La variable d'environnement GROQ_API_KEY est PRIORITAIRE sur la valeur
        # du fichier : c'est la bonne pratique pour un secret (on ne le laisse pas
        # trainer dans config.yaml) et ca evite qu'une vieille cle en dur dans le
        # fichier ne masque la cle a jour de l'environnement.
        self._groq_key     = os.environ.get("GROQ_API_KEY") or cfg.get("groq_api_key") or ""
        self._groq_model   = cfg.get("groq_model", "llama-3.3-70b-versatile")
        # Selection dynamique : modele rapide pour les demandes simples (si configure)
        self._groq_model_fast = cfg.get("groq_model_fast") or ""
        # Effort de raisonnement des modeles gpt-oss (low/medium/high). Leurs
        # tokens de reflexion sont decomptes de max_tokens : une reponse vide
        # (« [NOVA] » muet) a ete vue apres 1,6 s de generation. « low » garde
        # la reflexion courte pour une reponse vocale, et va plus vite.
        self._groq_reasoning_effort = cfg.get("groq_reasoning_effort", "low")
        # Attente max d'un quota Groq (429) avant de basculer sur Ollama : cf.
        # _attendre_groq. 0 = toujours basculer tout de suite (ancien comportement).
        self._groq_max_wait_s = float(cfg.get("groq_max_wait_s", 20))
        self._max_turns    = cfg.get("max_history_turns", 0)
        self._confirm_destructive = cfg.get("confirm_destructive", False)
        # Nombre max d'aller-retours d'outils (planification multi-etapes)
        self._max_iter = int(cfg.get("max_tool_iterations", MAX_TOOL_ITERATIONS))
        # Chainage sequentiel des actions : apres avoir execute des outils, on
        # refait un tour LLM pour qu'il puisse enchainer l'etape suivante (elle
        # peut dependre du resultat precedent) ou conclure lui-meme.
        # false = raccourci historique : la phrase de l'outil est renvoyee telle
        # quelle (plus rapide, mais pas d'enchainement).
        self._chain_actions = bool(cfg.get("chain_actions", True))
        # Pas de relance apres un outil a phrase finale (OUTILS_PHRASE_FINALE).
        self._conclure_outils_finaux = bool(cfg.get("conclure_outils_finaux", True))
        # Resume automatique de l'historique long (evite de tronquer betement)
        self._summarize_history = bool(cfg.get("summarize_history", False))
        # Selection intelligente des outils : n'envoyer au modele que les outils
        # PERTINENTS pour la phrase (permet d'avoir des centaines d'outils sans
        # alourdir chaque requete). "smart" (defaut) | "all".
        self._tool_selection = (cfg.get("tool_selection") or "smart").lower()
        self._tool_topk = int(cfg.get("tool_topk", 18))
        # Mode "fixe" (cache de prompt Groq) : outils envoyes EN PLUS du noyau.
        self._outils_fixes = list(cfg.get("outils_fixes") or OUTILS_FIXES_DEFAUT)
        # Conscience du contexte : injecter la fenetre/app active dans le contexte.
        self._context_awareness = bool(cfg.get("context_awareness", True))

        # Backend vision : "groq" (defaut, marche sans install) ou "ollama"
        # (necessite un modele vision Ollama installe, ex: ollama pull qwen2.5vl:7b)
        vision_backend = (cfg.get("vision_backend") or "groq").lower()
        vision_model = cfg.get("groq_vision_model") or DEFAULT_GROQ_VISION_MODEL
        if not cfg.get("groq_vision_model"):
            log.info("[VISION] llm.groq_vision_model absent de la config -> "
                     f"utilisation du defaut {DEFAULT_GROQ_VISION_MODEL}.")
        self._vision_cfg = {
            "skip_ollama": vision_backend != "ollama",
            "ollama_url": self._ollama_url,
            "ollama_vision_model": cfg.get("ollama_vision_model", "qwen2.5vl:7b"),
            "groq_api_key": self._groq_key,
            "groq_vision_model": vision_model,
        }

        self._confirm = confirm_callback or (lambda desc: True)
        self._on_tool = tool_callback   # appele (name) avant l'execution d'un outil (indicateur UI)
        self._history = []
        self._groq_rate_limited = False
        self._groq_rate_limited_at = 0.0
        self._groq_retry_after = 0        # secondes annoncees par Groq sur un 429
        self._tools_core_only = False
        # Relance d'une demande multiple : tous les outils du 1er appel (cf. chat).
        self._relance_complete = False
        # Delai max pour Ollama. Un modele trop gros pour la VRAM tourne en
        # partie sur le CPU : il peut mettre 100 s et donner l'impression que
        # Nova est plantee. Mieux vaut abandonner et le dire.
        self._ollama_timeout = int(cfg.get("ollama_timeout", 45))
        # Nombre max d'appels au modele pour UNE demande. Au-dela, on conclut
        # avec ce que les outils ont renvoye : un appel supplementaire juste
        # pour faire dire « c'est fait » coute une requete et du quota.
        self._max_llm_calls = max(1, int(cfg.get("max_llm_calls_per_turn", 2)))
        # Ollama mis de cote un moment apres un depassement de delai : sans ca,
        # chaque demande suivante repayait 45 s d'attente pour rien.
        self._ollama_slow_until = 0.0

        self._use_ollama = self._mode in ("ollama", "fallback")
        self._use_groq   = self._mode in ("groq", "fallback")
        self._ollama_ok  = self._check_ollama() if self._use_ollama else False

        if self._mode == "groq":
            log.info(f"[LLM] Mode GROQ uniquement -> {self._groq_model}")
        elif self._mode == "ollama":
            status = "disponible" if self._ollama_ok else "INDISPONIBLE"
            log.info(f"[LLM] Mode OLLAMA uniquement -> {self._ollama_model} ({status})")
        else:
            secours = "disponible" if self._ollama_ok else "NON lancé (pas de secours)"
            log.info(f"[LLM] Mode FALLBACK -> Groq d'abord, Ollama en secours ({secours})")

        # Trace claire de la cle Groq : source et presence (sans jamais l'afficher)
        if self._use_groq:
            if self._groq_key:
                src = "variable d'environnement" if os.environ.get("GROQ_API_KEY") else "config.yaml"
                log.info(f"[LLM] Cle Groq chargee depuis {src} (…{self._groq_key[-4:]}).")
            else:
                log.info("[LLM] Attention : mode utilise Groq mais AUCUNE cle trouvee "
                      "(ni GROQ_API_KEY, ni config.yaml).")

        # Embeddings pour la selection semantique des outils (si mode "embedding").
        # Charges EN ARRIERE-PLAN : `import sentence_transformers` coute ~17 s a lui
        # seul (sklearn, transformers), soit pres de la moitie des ~39 s de
        # demarrage de Nova. Le premier choix d'outils attend la fin du
        # chargement (cf. _attendre_embeddings), pas le demarrage.
        self._embed_model = None
        self._tool_vecs = None
        self._emb_schemas = None
        self._embed_pret = threading.Event()

        def _charge():
            try:
                self._init_embeddings()
            finally:
                self._embed_pret.set()

        threading.Thread(target=_charge, name="embeddings", daemon=True).start()

    # ------------------------------------------------------------------
    def _init_embeddings(self):
        """Charge un modele d'embeddings et pre-calcule les vecteurs des outils,
        pour une selection SEMANTIQUE (mode tool_selection: 'embedding').
        Repli silencieux sur les mots-cles si indisponible."""
        # "fixe" en a besoin aussi : c'est l'echappatoire hors du jeu fixe.
        if self._tool_selection not in ("embedding", "fixe"):
            return
        try:
            from sentence_transformers import SentenceTransformer
            import numpy as np
            log.info("[TOOLS] Chargement du modele d'embeddings (1re fois : telechargement)...")
            # D'abord depuis le disque, sans reseau : sinon ~20 requetes HEAD vers
            # HuggingFace a CHAQUE demarrage (~6 s, et un demarrage qui depend
            # du reseau). En ligne seulement si le modele n'a jamais ete telecharge.
            try:
                modele = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2",
                                             local_files_only=True)
            except Exception:
                modele = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
            self._embed_model = modele
            self._emb_schemas = list(TOOL_SCHEMAS)
            texts = [(s["function"]["name"].replace("_", " ") + ". "
                      + s["function"].get("description", "") + " "
                      + _TOOL_HINTS.get(s["function"]["name"], "")) for s in self._emb_schemas]

            # Cache disque : re-encoder 80+ descriptions a CHAQUE demarrage est
            # inutile, elles ne changent que si un outil est ajoute/modifie.
            # La cle est un hash des textes : toute modification invalide le cache.
            cached = self._load_tool_vectors(texts)
            if cached is not None:
                self._tool_vecs = cached
                log.info("[TOOLS] Vecteurs d'outils relus du cache (%d outils).", len(texts))
            else:
                self._tool_vecs = np.asarray(
                    self._embed_model.encode(texts, normalize_embeddings=True), dtype="float32")
                self._save_tool_vectors(texts, self._tool_vecs)
                log.info("[TOOLS] Selection SEMANTIQUE active (%d outils vectorises).", len(texts))
        except Exception as e:
            log.info("[TOOLS] Embeddings indisponibles (%s) -> repli sur les mots-cles.", e)
            self._embed_model = None

    # --- Cache disque des vecteurs d'outils ---------------------------------
    _VEC_CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              ".nova_cache", "tool_vectors.npz")

    @staticmethod
    def _tool_texts_key(texts):
        import hashlib
        h = hashlib.sha256()
        h.update("paraphrase-multilingual-MiniLM-L12-v2".encode("utf-8"))
        for t in texts:
            h.update(t.encode("utf-8", "replace"))
            h.update(b"\x00")
        return h.hexdigest()

    def _load_tool_vectors(self, texts):
        """Vecteurs en cache si les descriptions d'outils n'ont pas bouge, sinon None."""
        try:
            import numpy as np
            if not os.path.exists(self._VEC_CACHE):
                return None
            data = np.load(self._VEC_CACHE, allow_pickle=False)
            if str(data["key"]) != self._tool_texts_key(texts):
                return None
            vecs = data["vecs"]
            return vecs if vecs.shape[0] == len(texts) else None
        except Exception as e:
            log.info("[TOOLS] Cache de vecteurs illisible (%s), re-encodage.", e)
            return None

    def _save_tool_vectors(self, texts, vecs):
        try:
            import numpy as np
            os.makedirs(os.path.dirname(self._VEC_CACHE), exist_ok=True)
            np.savez(self._VEC_CACHE, key=np.array(self._tool_texts_key(texts)), vecs=vecs)
        except Exception as e:
            log.info("[TOOLS] Cache de vecteurs non ecrit (%s) : sans consequence.", e)

    def chat(self, user_message: str, on_delta=None) -> str:
        """on_delta : callback optionnel(fragment_texte) pour le streaming des tokens.
        Sans on_delta, comportement identique a avant (aucun risque de regression)."""
        self._history.append({"role": "user", "content": user_message})
        self._compress_history_if_needed()

        # Garde-fou du chainage : empeche le modele de rejouer en boucle le meme
        # outil avec les memes arguments dans un seul echange (il voit desormais
        # les resultats, certains modeles ont tendance a "confirmer" en refaisant).
        done_calls = set()
        # Phrases produites par les outils DEPUIS LE DEBUT de ce tour. Elles
        # servent de conclusion de secours : si le modele devient injoignable
        # apres avoir agi, on dit ce qui a ete fait au lieu d'une erreur.
        turn_phrases = []
        appels_llm = 0
        self._relance_complete = False

        for iteration in range(self._max_iter):
            # BUDGET D'APPELS : un dernier aller-retour juste pour faire dire
            # « c'est fait » au modele coute une requete entiere (et le quota
            # tokens/minute). Une fois le budget epuise, on conclut nous-memes
            # avec ce que les outils ont deja renvoye.
            if appels_llm >= self._max_llm_calls and turn_phrases:
                log.info("[LLM] Budget d'appels atteint (%d) : conclusion locale.", appels_llm)
                return self._conclude(turn_phrases)

            # Tours de relance : catalogue d'outils reduit au noyau (cf.
            # _current_tools) pour ne pas doubler la consommation de tokens.
            self._tools_core_only = iteration > 0
            message = self._call_llm_stream(on_delta) if on_delta else self._call_llm()
            appels_llm += 1
            if message is None:
                # Des actions ont deja eu lieu : ne PAS repondre « je n'arrive
                # pas a joindre le modele » alors qu'elles ont reussi.
                if turn_phrases:
                    log.info("[LLM] Modele injoignable, mais les actions ont abouti : "
                             "conclusion locale.")
                    return self._conclude(turn_phrases)
                # Message adapte a la cause reelle plutot qu'un generique
                if self._groq_rate_limited and not self._ollama_usable():
                    fallback = self._message_quota()
                elif not self._groq_key and not self._ollama_ok:
                    fallback = "No model is configured. Check your Groq key, or start Ollama."
                else:
                    fallback = "Sorry, I can't reach the model."
                self._history.append({"role": "assistant", "content": fallback})
                return fallback

            tool_calls = message.get("tool_calls")

            if not tool_calls:
                content = self._sanitize_reply((message.get("content") or "").strip())
                # Reponse vide (gpt-oss a tout depense en reflexion) : Nova
                # restait muette, sans rien dire. Ce que les outils ont deja
                # fait vaut mieux qu'un silence ; sinon, on le DIT.
                if not content:
                    if turn_phrases:
                        return self._conclude(turn_phrases)
                    content = "Sorry, I lost my train of thought. Can you say that again?"
                self._history.append({"role": "assistant", "content": content})
                return content

            # --- Le LLM veut appeler des outils ---
            # 1. Normalise chaque tool_call (id garanti, arguments en dict)
            normalized_calls = []
            for call in tool_calls:
                call_id = call.get("id") or f"call_{uuid.uuid4().hex[:8]}"
                fn = call["function"]
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                normalized_calls.append({
                    "id": call_id,
                    "name": fn["name"],
                    "args": args,
                })

            multiple = _demande_multiple(user_message, normalized_calls)
            # La 2e action peut demander un outil hors du noyau : « ouvre le
            # bloc-notes et mets un minuteur » ne posait jamais le minuteur.
            self._relance_complete = multiple

            # 2. Stocke un message assistant PROPRE (format standard, sans champs parasites)
            self._history.append({
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": json.dumps(c["args"])},
                    }
                    for c in normalized_calls
                ],
            })

            # 3. Execute chaque outil et ajoute son resultat A L'HISTORIQUE.
            #
            # L'historique n'est JAMAIS purge : la trace complete (quel outil,
            # quels arguments, quel resultat) reste disponible. C'est ce qui
            # permet a la fois le chainage sequentiel ("ouvre le bloc-notes PUIS
            # ecris X") et la memoire des actions ("rouvre le fichier de tout a
            # l'heure"). Ollama ne digere pas les tool_calls dans le contexte :
            # ce n'est plus regle en effacant, mais en serialisant autrement
            # pour lui (_flatten_for_ollama).
            phrases = []          # phrases prêtes à dire, dans l'ordre d'exécution
            executes = []         # outils réellement exécutés dans ce batch
            saw_raw_result = False
            saw_refusal = False
            # Ouvertures automatiques a injecter APRES la boucle : un message
            # 'tool' doit suivre immediatement l'assistant qui l'a demande. Si
            # on inserait l'appel open_file au milieu, les resultats des autres
            # outils du meme batch se retrouveraient orphelins et Groq
            # rejetterait la requete suivante (400).
            autoopen = []

            for c in normalized_calls:
                name, args, call_id = c["name"], c["args"], c["id"]

                if self._confirm_destructive and is_destructive(name, args):
                    if not self._confirm(_decris_action(name, args)):
                        saw_refusal = True
                        self._record_tool_result(
                            call_id, name,
                            "ACTION ANNULEE par l'utilisateur. Ne pas pretendre l'avoir faite.")
                        continue

                signature = (name, json.dumps(args, sort_keys=True))
                if signature in done_calls:
                    log.info(f"[TOOL] {name}({args}) deja execute dans cet echange : ignore.")
                    self._record_tool_result(
                        call_id, name,
                        "DEJA FAIT dans cet echange (meme outil, memes arguments). "
                        "Ne le rappelle pas : conclus par une phrase courte.")
                    continue
                done_calls.add(signature)

                log.info(f"[TOOL] {name}({args})")
                if self._on_tool:
                    try:
                        self._on_tool(name)
                    except Exception:
                        pass
                result = str(execute_tool(name, args, self._vision_cfg))
                log.info(f"[TOOL] -> {result}")
                self._record_tool_result(call_id, name, result)
                executes.append(name)

                if name in RAW_RESULT_TOOLS:
                    saw_raw_result = True
                else:
                    phrases.append(result)

                # search_files : quand la cible est certaine, on ouvre le fichier
                # en code plutot que de laisser le modele recopier un chemin
                # Windows (il mange les antislashs). On note l'ouverture ici,
                # elle sera executee juste apres la boucle (cf. `autoopen`).
                # Seulement si tu as demande d'OUVRIR : « ou est mon TD3 ? »
                # ouvrait le fichier au lieu de repondre.
                if name == "search_files" and _RE_OUVRIR.search(user_message):
                    path_autoopen = self._autoopen_path(result)
                    if path_autoopen:
                        autoopen.append(path_autoopen)

            # 3b. Ouvertures automatiques, une fois TOUS les resultats du batch
            # enregistres. Chacune est tracee comme un vrai appel d'outil : Nova
            # se souvient donc du fichier qu'elle vient d'ouvrir.
            for path_autoopen in autoopen:
                log.info(f"[TOOL] open_file({path_autoopen!r})  [auto apres search]")
                open_result = str(execute_tool(
                    "open_file", {"path": path_autoopen}, self._vision_cfg))
                log.info(f"[TOOL] -> {open_result}")
                self._record_tool_call("open_file", {"path": path_autoopen}, open_result)
                saw_raw_result = False        # la question est reglee
                phrases.append(open_result)   # ce que l'ouverture a VRAIMENT donne

            # 4. Reboucler ou repondre tout de suite ?
            #
            # chain_actions: true (defaut) -> on refait un tour LLM apres chaque
            #   batch d'outils. C'est ce qui permet a Nova d'enchainer une etape
            #   qui depend de la precedente, et de conclure elle-meme. Cout :
            #   ~1 s sur la confirmation VOCALE (l'action, elle, a deja eu lieu).
            # chain_actions: false -> raccourci : on renvoie directement la phrase
            #   des outils d'action (latence minimale, pas de chainage sequentiel).
            turn_phrases.extend(phrases)

            # Outils a PHRASE FINALE (meteo, heure, minuteur, musique...) : leur
            # resultat est deja la reponse, et rien ne s'enchaine apres eux.
            # Rappeler le modele pour la reformuler coutait une requete entiere
            # (~2 000 tokens, ~1 s) et, une fois, un mensonge : « playing your
            # favorite tracks now » sur un Deezer qui ne jouait rien (25/10).
            # Un echec (FAILED) garde la relance : le modele peut s'y adapter.
            if (self._conclure_outils_finaux and phrases and executes
                    and not saw_raw_result and not saw_refusal and not autoopen
                    and set(executes) <= OUTILS_PHRASE_FINALE
                    and not multiple
                    and not any(p.startswith("FAILED") for p in phrases)):
                log.info("[LLM] Outil a phrase finale (%s) : reponse sans relance.",
                         ", ".join(executes))
                return self._conclude(turn_phrases)

            if self._chain_actions or saw_raw_result or saw_refusal or not phrases:
                continue

            answer = " ".join(p for p in phrases if p).strip()
            self._history.append({"role": "assistant", "content": answer})
            return answer

        # Boucle epuisee (max_tool_iterations) : on rend ce qu'on a plutot qu'une
        # phrase generique, et on laisse la trace dans l'historique.
        if turn_phrases:
            return self._conclude(turn_phrases)
        fallback = self._last_tool_phrase() or "I've done what you asked."
        self._history.append({"role": "assistant", "content": fallback})
        return fallback

    def _conclude(self, phrases):
        """Conclut le tour avec les phrases deja produites par les outils,
        sans depenser un appel LLM supplementaire."""
        vues, retenues = set(), []
        for p in phrases:
            p = (p or "").strip()
            if p and p not in vues:
                vues.add(p)
                retenues.append(p)
        answer = " ".join(retenues).strip() or "Done."
        self._history.append({"role": "assistant", "content": answer})
        return answer

    # ------------------------------------------------------------------
    @staticmethod
    def _autoopen_path(result_str: str):
        """Chemin a ouvrir automatiquement apres un search_files, ou None."""
        # Format de files_tool.search_files. Reste en francais ici apres la
        # traduction de l'outil (fdf4973) : l'ouverture automatique ne se
        # declenchait plus, et la doublure du test, francaise aussi, le cachait.
        if result_str.startswith("File found: "):
            return result_str[len("File found: "):].strip()
        if "[EXACT]" in result_str:
            for line in result_str.splitlines():
                if "[EXACT]" in line:
                    return line.strip().replace(" [EXACT]", "").strip()
        return None

    def _record_tool_result(self, call_id, name, content):
        """Ajoute un message 'tool' a l'historique (resultat tronque pour la trace)."""
        self._history.append({
            "role": "tool", "tool_call_id": call_id, "name": name,
            "content": self._trim_result(content),
        })

    def _record_tool_call(self, name, args, result):
        """Enregistre un appel d'outil declenche par le CODE (pas par le modele),
        au meme format qu'un appel normal, pour que le modele le voie aussi."""
        call_id = f"call_{uuid.uuid4().hex[:8]}"
        self._history.append({
            "role": "assistant", "content": "",
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}],
        })
        self._record_tool_result(call_id, name, result)

    @staticmethod
    def _trim_result(content: str) -> str:
        content = str(content)
        if len(content) <= HISTORY_TOOL_RESULT_MAX:
            return content
        return content[:HISTORY_TOOL_RESULT_MAX] + "\n… [tronqué dans l'historique]"

    def _last_tool_phrase(self):
        """Derniere phrase produite par un outil (pour ne pas repondre a vide)."""
        for m in reversed(self._history):
            if m.get("role") == "tool" and m.get("name") not in RAW_RESULT_TOOLS:
                return (m.get("content") or "").strip()
        return ""

    def note_exchange(self, user_message: str, assistant_message: str):
        """Enregistre un echange traite SANS le LLM (routeur d'intentions local).

        Sans ca, l'historique a un trou : « quelle heure ? » puis « et dans trois
        heures ? » repartait de zero, le cerveau n'ayant jamais vu la question.
        """
        if not (user_message or "").strip():
            return
        self._history.append({"role": "user", "content": user_message})
        self._history.append({"role": "assistant", "content": assistant_message or ""})
        self._compress_history_if_needed()

    def clear_history(self):
        self._history.clear()
        log.info("[LLM] Historique efface.")

    # ------------------------------------------------------------------

    @staticmethod
    def _flatten_for_ollama(history):
        """Serialise l'historique pour Ollama, qui renvoie HTTP 400 des qu'il voit
        un champ 'tool_calls' dans le contexte.

        On ne SUPPRIME plus la trace des outils (c'etait la cause de l'amnesie
        de Nova) : on l'aplatit en texte que le modele comprend sans planter.

            assistant + tool_calls  ->  (garde seulement l'eventuel texte)
            tool                    ->  system: "Observation ... : ..."

        Le resultat prend le role SYSTEM et non assistant. Avec le role
        assistant, les modeles locaux recopiaient la trace mot pour mot dans
        leur reponse (Nova a deja dit a voix haute :
        « [action] type_text({"text": "Bonjour"}) -> J'ai ecrit... »).
        Un message systeme se lit comme une consigne technique, pas comme un
        exemple de reponse a imiter.
        """
        pending = {}          # tool_call_id -> "nom(args)"
        out = []
        for m in history:
            role = m.get("role")
            if role == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    fn = tc.get("function") or {}
                    nom = fn.get("name", "outil")
                    args = fn.get("arguments") or ""
                    if isinstance(args, str) and len(args) > 160:
                        args = args[:160] + "…"
                    pending[tc.get("id")] = f"{nom} {args}".strip()
                texte = (m.get("content") or "").strip()
                if texte:
                    out.append({"role": "assistant", "content": texte})
            elif role == "tool":
                label = pending.get(m.get("tool_call_id")) or (m.get("name") or "outil")
                out.append({"role": "system",
                            "content": (f"{OBSERVATION_PREFIX}{label} — résultat : "
                                        f"{m.get('content') or ''}")})
            else:
                out.append({"role": role, "content": m.get("content") or ""})
        return out

    @staticmethod
    def _sanitize_reply(content: str) -> str:
        """Retire une recopie du format interne de trace d'outils.

        Filet de securite : meme avec le role systeme, un petit modele peut
        repondre litteralement « [action] type_text({...}) -> J'ai ecrit... ».
        On garde alors uniquement la phrase apres la fleche.
        """
        if not content:
            return content
        texte = content.strip()
        m = _RE_TRACE_ECHO.match(texte)
        if m:
            reste = (m.group("apres") or "").strip()
            if reste:
                log.info("[LLM] Trace d'outil recopiee par le modele : nettoyee.")
                return reste
        return content

    def _build_messages(self, for_ollama: bool = False):
        # Sur une relance, prompt systeme condense (cf. RELANCE_PROMPT_TEMPLATE) :
        # les regles completes ont deja guide le 1er appel.
        prompt = (self._system_prompt_court if getattr(self, "_tools_core_only", False)
                  else self._system_prompt)
        messages = [{"role": "system", "content": prompt}]
        # Conscience du contexte : fenetre/application active en ce moment.
        if self._context_awareness:
            try:
                from core.context import active_context
                ctx = active_context()
                if ctx:
                    messages.append({"role": "system", "content": "Contexte actuel — " + ctx})
            except Exception:
                pass
        history = self._history

        if self._max_turns > 0:
            # On garde environ les N derniers echanges, mais on ne coupe JAMAIS
            # au milieu d'une sequence outil : un message 'assistant' avec
            # tool_calls doit toujours etre suivi de ses resultats 'tool'.
            # On cherche donc un point de coupe propre = un message 'user'.
            approx = self._max_turns * 4
            if len(history) > approx:
                cut = len(history) - approx
                # On avance le point de coupe jusqu'au prochain message 'user'
                while cut < len(history) and history[cut].get("role") != "user":
                    cut += 1
                if cut < len(history):
                    history = history[cut:]
                # sinon (pas trouve de user), on garde tout par securite

        messages.extend(self._flatten_for_ollama(history) if for_ollama else history)
        return messages

    def _call_llm(self):
        # MODE GROQ PUR
        if self._mode == "groq":
            msg = self._call_groq()
            if msg is None and self._attendre_groq():
                msg = self._call_groq()
            return msg

        # MODE OLLAMA PUR
        if self._mode == "ollama":
            return self._call_ollama() if self._ollama_usable() else None

        # MODE FALLBACK : Groq d'abord (rapide, intelligent),
        # Ollama en secours uniquement si Groq est rate-limited (429).
        # Le flag _groq_rate_limited se reinitialise apres 60s pour redonner
        # sa chance a Groq (les limites Groq se reset toutes les minutes).
        if self._groq_rate_limited and (self._groq_ready() or self._attendre_groq()):
            self._groq_rate_limited = False

        if self._use_groq and not self._groq_rate_limited:
            msg = self._call_groq()
            if msg is None and self._attendre_groq():
                msg = self._call_groq()
            if msg is not None:
                return msg
            # Groq a eu un 429 : on bascule sur Ollama
            if self._groq_rate_limited and self._ollama_usable():
                log.info("[LLM] Bascule sur Ollama (quota Groq atteint).")
                return self._call_ollama()
            # Autre erreur Groq (timeout, 400...) : on reessaie pas Ollama,
            # on laisse l'utilisateur reposer sa question.
            return None

        # Groq rate-limited : Ollama de secours
        if self._use_ollama and self._ollama_usable():
            return self._call_ollama()

        return None

    def _attendre_groq(self):
        """Apres un 429 a delai COURT, attendre Groq plutot que basculer.

        Scenario reel (nova.log, 18:46:22) : Groq demandait 14 s ; la bascule
        sur Ollama a coute 31 s (et 45 s, puis abandon, la fois d'avant), pour
        une reponse moins bonne. Au-dela de llm.groq_max_wait_s, on garde la
        bascule : mieux vaut une reponse lente que pas de reponse.
        Renvoie True si l'attente a eu lieu et que Groq peut etre rappele.
        """
        if not self._groq_rate_limited:
            return False
        reste = self._groq_retry_after - (time.time() - self._groq_rate_limited_at)
        if not (0 < self._groq_retry_after and reste <= self._groq_max_wait_s):
            return False
        if reste > 0:
            log.info("[LLM] Quota Groq : j'attends %.0fs au lieu de basculer sur Ollama.", reste)
            time.sleep(reste)
        self._groq_rate_limited = False
        return True

    def _groq_ready(self):
        """Groq est-il de nouveau utilisable ?

        On respecte le delai que Groq a lui-meme annonce (retry-after) au lieu
        d'un 60 s arbitraire : sur un depassement tokens/minute, l'attente reelle
        est souvent de 15 a 30 s. Attendre 60 s bloquait Nova pour rien.
        """
        attente = self._groq_retry_after or 60
        return (time.time() - self._groq_rate_limited_at) > attente

    def _ollama_usable(self):
        """False tant qu'Ollama est en penitence apres un depassement de delai."""
        if not self._ollama_ok:
            return False
        if time.time() < self._ollama_slow_until:
            return False
        return True

    def _note_ollama_slow(self):
        """Met Ollama de cote 5 minutes apres un timeout, et explique pourquoi."""
        self._ollama_slow_until = time.time() + 300
        log.info("[LLM] Ollama n'a pas repondu en %ds : mis de cote 5 minutes. "
                 "Verifie qu'il tourne (ollama ps) et que le modele tient dans ta "
                 "VRAM — sinon il s'execute en partie sur le CPU et depasse toujours "
                 "le delai. Essaie un modele plus petit (llm.ollama_model).",
                 self._ollama_timeout)

    def _check_ollama(self):
        try:
            r = requests.get(f"{self._ollama_url}/api/tags", timeout=2)
            return r.status_code == 200
        except Exception:
            return False

    def _call_ollama(self):
        try:
            t0 = time.time()
            r = requests.post(
                f"{self._ollama_url}/api/chat",
                json={
                    "model": self._ollama_model,
                    "messages": self._build_messages(for_ollama=True),
                    "tools": self._current_tools(),
                    "stream": False,
                },
                timeout=self._ollama_timeout,
            )
            if r.status_code != 200:
                log.info(f"[LLM] Ollama HTTP {r.status_code}")
                return None
            log.info(f"[LLM] Ollama ({time.time()-t0:.1f}s)")
            return r.json()["message"]
        except requests.exceptions.ReadTimeout:
            self._note_ollama_slow()
            return None
        except Exception as e:
            log.info(f"[LLM] Ollama erreur : {e}")
            return None

    def _groq_options_raisonnement(self):
        """reasoning_effort, seulement pour gpt-oss : les autres modeles Groq
        (Llama...) ne le connaissent pas et pourraient refuser la requete."""
        if self._groq_reasoning_effort and "gpt-oss" in (self._groq_model or ""):
            return {"reasoning_effort": self._groq_reasoning_effort}
        return {}

    @staticmethod
    def _appel_depuis_echec(erreur):
        """Reconstitue l'appel d'outil que Groq a REJETE pour un argument null.

        gpt-oss remplit les parametres optionnels avec null (« folder: null »
        pour search_files) ; Groq valide le schema et rejette l'appel
        (tool_use_failed), alors que l'intention est claire. Verifie : « Ouvre
        TD3.pdf » echouait 3 fois sur 3 avec 12 outils exposes, a la
        temperature de Nova. failed_generation contient l'appel voulu : on le
        rejoue sans les null, sans nouvelle requete. Tout autre rejet -> None.
        """
        erreur = erreur or {}
        if (erreur.get("code") != "tool_use_failed"
                or "got null" not in (erreur.get("message") or "")):
            return None
        try:
            brut = json.loads(erreur.get("failed_generation") or "")
            tool_calls = []
            for appel in (brut if isinstance(brut, list) else [brut]):
                args = appel.get("arguments") or {}
                if isinstance(args, str):
                    args = json.loads(args)
                args = {k: v for k, v in args.items() if v is not None}
                tool_calls.append({"id": f"call_{uuid.uuid4().hex[:8]}", "type": "function",
                                   "function": {"name": appel["name"],
                                                "arguments": json.dumps(args, ensure_ascii=False)}})
        except Exception:
            return None
        log.info("[LLM] Groq a rejete un appel pour un argument null : rejoue sans (%s).",
                 ", ".join(c["function"]["name"] for c in tool_calls))
        return {"content": "", "tool_calls": tool_calls}

    @staticmethod
    def _raisonnement_minimal(modele):
        """Reflexion la plus courte que le modele accepte, pour les appels
        internes (resume d'historique) : sa reflexion est prise sur max_tokens.
        qwen3 sait la couper (« none ») ; gpt-oss non, son minimum est « low »
        et il refuserait « none ». Les autres modeles n'ont pas ce parametre."""
        modele = modele or ""
        if "qwen3" in modele:
            return {"reasoning_effort": "none"}
        if "gpt-oss" in modele:
            return {"reasoning_effort": "low"}
        return {}

    @staticmethod
    def _log_reponse_vide(fin):
        """Trace la cause d'une reponse vide : avant, Nova restait muette sans
        laisser d'indice. finish_reason=length = reflexion trop longue."""
        log.info(f"[LLM] Groq : reponse VIDE (finish_reason={fin}).")

    def _call_groq(self):
        if not self._groq_key:
            return None

        # Groq/Llama genere parfois un format d'appel d'outil invalide (erreur 400
        # tool_use_failed), de maniere intermittente. La solution recommandee par Groq :
        # reessayer en augmentant la temperature. On tente jusqu'a 3 fois.
        temperatures = [0.3, 0.6, 0.9]
        messages, outils = self._build_messages(), self._current_tools()
        self._log_taille_requete(messages, outils)
        for attempt, temp in enumerate(temperatures):
            try:
                t0 = time.time()
                r = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self._groq_key}",
                             "Content-Type": "application/json"},
                    json={
                        "model": self._groq_model,
                        "messages": messages,
                        "tools": outils,
                        "tool_choice": "auto",
                        "temperature": temp,
                        "max_tokens": 512,
                        **self._groq_options_raisonnement(),
                    },
                    timeout=20,
                )
                if r.status_code == 200:
                    log.info(f"[LLM] Groq ({time.time()-t0:.1f}s)")
                    self._log_usage(r.json().get("usage"))
                    choix = r.json()["choices"][0]
                    message = choix["message"]
                    if not message.get("content") and not message.get("tool_calls"):
                        self._log_reponse_vide(choix.get("finish_reason"))
                    return message

                # Requete trop grande (413 / TPM) : on bascule sur Ollama si dispo
                if r.status_code == 413 or (r.status_code == 400 and "too large" in r.text.lower()):
                    self._note_rate_limit(r)
                    log.info("[LLM] Groq : requête trop grande (413/TPM). "
                             "Réduis llm.tool_topk pour alléger.")
                    return None

                # Erreur 400 tool_use_failed : d'abord l'appel voulu, rejoue sans
                # ses arguments null (aucune requete en plus) ; sinon on reessaie
                # avec une temperature plus haute.
                if r.status_code == 400 and "tool_use_failed" in r.text:
                    try:
                        repare = self._appel_depuis_echec(r.json().get("error"))
                    except Exception:
                        repare = None
                    if repare:
                        return repare
                    if attempt < len(temperatures) - 1:
                        log.info(f"[LLM] Groq tool_use_failed, nouvel essai (temp={temperatures[attempt+1]})...")
                        continue
                    # Dernier essai echoue : on purge le tour incomplet
                    log.info(f"[LLM] Groq tool_use_failed apres {len(temperatures)} essais.")
                    self._recover_from_bad_state()
                    return None

                # Erreur 429 : quota Groq epuise -> on le signale pour basculer sur Ollama
                if r.status_code == 429:
                    self._note_rate_limit(r)
                    if not self._ollama_ok:
                        log.info("[LLM] Ollama non lancé : aucun secours disponible.")
                    return None

                # Erreur 401/403 : cle invalide, revoquee ou mal formee
                if r.status_code in (401, 403):
                    log.info(f"[LLM] Groq HTTP {r.status_code} : cle API refusee "
                          f"(revoquee, invalide, ou variable GROQ_API_KEY pas rechargee). "
                          f"Verifie ta cle sur console.groq.com et relance le terminal.")
                    return None

                # Autre erreur HTTP : on abandonne
                log.info(f"[LLM] Groq HTTP {r.status_code} : {r.text[:200]}")
                self._recover_from_bad_state()
                return None

            except Exception as e:
                log.info(f"[LLM] Groq erreur : {e}")
                return None
        return None

    def _note_rate_limit(self, response):
        """Enregistre un 429 Groq et le delai d'attente annonce.

        Groq indique le temps a patienter dans l'en-tete retry-after ou dans le
        corps ("Please try again in 24.5s"). Le connaitre permet de le DIRE a
        l'utilisateur au lieu de le laisser devant un silence.
        """
        self._groq_rate_limited = True
        self._groq_rate_limited_at = time.time()
        delai = 0
        try:
            entete = (response.headers or {}).get("retry-after")
            if entete:
                delai = int(float(entete))
        except Exception:
            pass
        if not delai:
            try:
                m = re.search(r"try again in ([\d.]+)\s*s", response.text or "", re.I)
                if m:
                    delai = int(float(m.group(1))) + 1
            except Exception:
                pass
        self._groq_retry_after = delai
        log.info("[LLM] Groq : quota atteint (429)%s.",
                 f", reessai conseille dans {delai}s" if delai else "")

    def _message_quota(self):
        """Phrase a dire quand plus aucun modele n'est joignable."""
        if self._groq_retry_after:
            return (f"I've hit my request limit. Try again in "
                    f"{self._groq_retry_after} seconds.")
        return ("I've hit my request limit for now. "
                "Try again in a minute.")

    def _recover_from_bad_state(self):
        """Retire les messages tool/assistant incomplets en fin d'historique
        pour eviter qu'une erreur de format bloque toute la conversation."""
        while self._history and self._history[-1].get("role") in ("tool", "assistant"):
            self._history.pop()

    # ------------------------------------------------------------------
    # Selection intelligente des outils (scalabilite : 100+ outils possibles)
    # ------------------------------------------------------------------
    def _last_user_message(self) -> str:
        for m in reversed(self._history):
            if m.get("role") == "user":
                return m.get("content") or ""
        return ""

    @staticmethod
    def _tokens(text):
        return set(re.findall(r"[a-zàâäéèêëïîôöùûüç0-9]+", (text or "").lower()))

    # Attente max du chargement des embeddings au premier choix d'outils. Le
    # chargement complet prend ~20 s ; au-dela, repli sur les mots-cles plutot
    # que de laisser une question sans reponse.
    ATTENTE_EMBEDDINGS_S = 30

    def _attendre_embeddings(self):
        pret = getattr(self, "_embed_pret", None)
        if pret is None or pret.is_set():
            return
        log.info("[TOOLS] Embeddings encore en chargement : j'attends (%ds max).",
                 self.ATTENTE_EMBEDDINGS_S)
        if not pret.wait(self.ATTENTE_EMBEDDINGS_S):
            log.info("[TOOLS] Embeddings toujours pas prets -> mots-cles pour cette fois.")

    def _jeu_fixe(self, message):
        """Mode 'fixe' : TOUJOURS les memes outils, dans le meme ordre.

        Le cache de prompt de Groq rembourse sur la limite par minute les tokens
        d'un debut de prompt deja vu, mais seulement s'il est IDENTIQUE, outils
        compris. La selection par phrase change les outils a chaque demande :
        0 token en cache, mesure. Avec un jeu fixe, ~1 requete sur 3 a eu 93 %
        de son prompt en cache (le cache depend du serveur Groq qui repond).
        Echappatoire : si l'outil le plus proche de la phrase n'est pas dans le
        jeu, selection dynamique pour cette demande — aucun outil n'est perdu.
        """
        noms = set(CORE_TOOLS) | set(self._outils_fixes)
        meilleur, similarite = self._outil_le_plus_proche(message)
        if meilleur and meilleur not in noms and similarite >= self.SEUIL_HORS_JEU_FIXE:
            log.info("[TOOLS] '%s' hors du jeu fixe (%.2f) : selection dynamique (sans cache).",
                     meilleur, similarite)
            return self._select_tools(message, dynamique=True)
        return [s for s in TOOL_SCHEMAS if s.get("function", {}).get("name") in noms]

    # Similarite minimale pour sortir du jeu fixe. Mesure sur les 32 phrases
    # reelles de nova.log : le bavardage (« Merci. », « Au revoir. ») a TOUJOURS
    # un outil « le plus proche », mais a 0,49 au plus (list_todos, flip_coin...).
    # Les vrais besoins hors jeu montent a 0,50-0,86 (capture d'ecran, batterie,
    # bitcoin, zip). Sans seuil, 17 phrases sur 32 perdaient le cache pour rien.
    SEUIL_HORS_JEU_FIXE = 0.50

    def _outil_le_plus_proche(self, message):
        """(nom, similarite) de l'outil le plus proche de la phrase, ou (None, 0)."""
        self._attendre_embeddings()
        if self._embed_model is None or self._tool_vecs is None:
            return None, 0.0
        try:
            import numpy as np
            qv = np.asarray(self._embed_model.encode([message], normalize_embeddings=True)[0],
                            dtype="float32")
            sims = self._tool_vecs @ qv
            i = int(np.argmax(sims))
            return self._emb_schemas[i]["function"]["name"], float(sims[i])
        except Exception:
            return None, 0.0

    def _select_tools(self, message, dynamique=False):
        """Renvoie le sous-ensemble d'outils a exposer au modele : le noyau
        (CORE_TOOLS) + les outils dont la description recoupe le mieux la phrase.
        En mode 'all' ou si peu d'outils, renvoie tout. Mode 'fixe' : cf. _jeu_fixe."""
        if self._tool_selection == "fixe" and not dynamique:
            return self._jeu_fixe(message)
        if self._tool_selection == "all" or len(TOOL_SCHEMAS) <= (len(CORE_TOOLS) + self._tool_topk):
            return TOOL_SCHEMAS
        core = [s for s in TOOL_SCHEMAS if s.get("function", {}).get("name") in CORE_TOOLS]

        # 1) Selection SEMANTIQUE par embeddings (la plus robuste), si disponible.
        self._attendre_embeddings()
        if self._embed_model is not None and self._tool_vecs is not None:
            try:
                import numpy as np
                qv = np.asarray(self._embed_model.encode([message], normalize_embeddings=True)[0],
                                dtype="float32")
                sims = self._tool_vecs @ qv
                extra = []
                for i in np.argsort(-sims):
                    sch = self._emb_schemas[int(i)]
                    if sch["function"]["name"] in CORE_TOOLS:
                        continue
                    extra.append(sch)
                    if len(extra) >= self._tool_topk:
                        break
                return core + extra
            except Exception as e:
                log.info("[TOOLS] Selection semantique en echec (%s) -> mots-cles.", e)

        # 2) Repli : selection par MOTS-CLES + synonymes.
        words = self._tokens(message)
        low = (message or "").lower()
        scored = []
        for schema in TOOL_SCHEMAS:
            fn = schema.get("function", {})
            name = fn.get("name", "")
            if name in CORE_TOOLS:
                continue
            toks = self._tokens(name.replace("_", " ") + " " + fn.get("description", "")
                                + " " + _TOOL_HINTS.get(name, ""))
            score = len(words & toks)
            if name.replace("_", " ") in low:   # nom de l'outil cite explicitement
                score += 3
            if score > 0:
                scored.append((score, schema))
        scored.sort(key=lambda x: x[0], reverse=True)
        return core + [s for _, s in scored[:self._tool_topk]]

    def _current_tools(self):
        """Outils exposes au modele pour l'appel en cours.

        Sur les tours de RELANCE (apres execution d'outils), on n'envoie que le
        noyau : le modele a deja choisi son outil, il lui reste a enchainer ou a
        conclure. Le catalogue complet coute ~5 000 tokens par requete, ce qui
        fait exploser la limite du palier gratuit Groq (8 000 tokens/minute) des
        le 2e appel d'un meme echange. Exception : une demande multiple garde le
        jeu du 1er appel (~800 tokens de plus), sinon sa suite est infaisable.
        """
        if getattr(self, "_tools_core_only", False) and not getattr(self, "_relance_complete", False):
            noyau = [s for s in TOOL_SCHEMAS
                     if s.get("function", {}).get("name") in CORE_TOOLS]
            return noyau or TOOL_SCHEMAS
        return self._select_tools(self._last_user_message())

    def _log_taille_requete(self, messages, tools):
        """Trace la taille approximative de la requete AVANT l'envoi (utile si
        elle echoue : 413, 429). Le compte reel suit la reponse (_log_usage).

        ~4,9 caracteres de JSON par token : mesure sur une vraie requete de Nova
        (prompt systeme + 28 outils), que Groq a comptee 3 838 tokens. L'ancien
        ratio de 3,6 affichait ~5 228 : 36 % de trop, de quoi mal regler le quota.
        """
        try:
            n = (len(json.dumps(messages, ensure_ascii=False))
                 + len(json.dumps(tools or [], ensure_ascii=False))) / 4.9
            log.info("[LLM] Requete ~%d tokens (%d outils exposes).",
                     int(n), len(tools or []))
        except Exception:
            pass

    @staticmethod
    def _log_usage(usage):
        """Trace le compte REEL de Groq : tokens envoyes, dont servis par le
        cache de prompt (rembourses sur la limite par minute), et generes."""
        if not usage:
            return
        try:
            cache = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            log.info("[LLM] Groq : %d tokens envoyes (%d en cache), %d generes.",
                     usage.get("prompt_tokens", 0), cache, usage.get("completion_tokens", 0))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # STREAMING des tokens (le texte de la reponse arrive au fur et a mesure)
    # ------------------------------------------------------------------
    def _call_llm_stream(self, on_delta):
        """Comme _call_llm mais en streaming : le contenu texte est envoye au fur
        et a mesure via on_delta(fragment). Renvoie le message complet (avec
        d'eventuels tool_calls assembles) comme _call_llm."""
        if self._mode == "groq":
            msg = self._call_groq_stream(on_delta)
            if msg is None and self._attendre_groq():
                msg = self._call_groq_stream(on_delta)
            return msg
        if self._mode == "ollama":
            return self._call_ollama_stream(on_delta) if self._ollama_usable() else None
        # FALLBACK
        if self._groq_rate_limited and (self._groq_ready() or self._attendre_groq()):
            self._groq_rate_limited = False
        if self._use_groq and not self._groq_rate_limited:
            msg = self._call_groq_stream(on_delta)
            if msg is None and self._attendre_groq():
                msg = self._call_groq_stream(on_delta)
            if msg is not None:
                return msg
            if self._groq_rate_limited and self._ollama_usable():
                log.info("[LLM] Bascule sur Ollama (streaming).")
                return self._call_ollama_stream(on_delta)
            return None
        if self._use_ollama and self._ollama_usable():
            return self._call_ollama_stream(on_delta)
        return None

    def _call_groq_stream(self, on_delta):
        if not self._groq_key:
            return None
        messages, outils = self._build_messages(), self._current_tools()
        self._log_taille_requete(messages, outils)
        try:
            t0 = time.time()
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {self._groq_key}",
                         "Content-Type": "application/json"},
                json={
                    "model": self._groq_model,
                    "messages": messages,
                    "tools": outils,
                    "tool_choice": "auto",
                    "temperature": 0.3,
                    "max_tokens": 512,
                    "stream": True,
                    **self._groq_options_raisonnement(),
                },
                timeout=30, stream=True,
            )
            if r.status_code == 429:
                self._note_rate_limit(r)
                return None
            if r.status_code == 413 or (r.status_code == 400 and "too large" in r.text.lower()):
                # Requete trop grande pour la limite de tokens/minute du modele.
                self._note_rate_limit(r)
                log.info("[LLM] Groq : requête trop grande (413/TPM). "
                         "Réduis llm.tool_topk pour alléger.")
                return None
            if r.status_code in (401, 403):
                log.info(f"[LLM] Groq HTTP {r.status_code} : clé refusée (streaming).")
                return None
            if r.status_code != 200:
                log.info(f"[LLM] Groq HTTP {r.status_code} (streaming) : {r.text[:200]}")
                self._recover_from_bad_state()
                return None

            content_parts, tool_acc, fin, usage = [], {}, None, None
            for raw in r.iter_lines():
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace")   # Groq renvoie de l'UTF-8
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                # En streaming, un rejet arrive DANS le flux, apres un HTTP 200 :
                # « data: {"error": {...}} ». Ignore, il donnait une reponse vide
                # (« Ouvre TD3.pdf » : 3 echecs sur 3, verifie).
                if obj.get("error"):
                    r.close()
                    repare = self._appel_depuis_echec(obj["error"])
                    if repare:
                        return repare
                    log.info("[LLM] Groq : erreur dans le flux : %s",
                             str(obj["error"].get("message"))[:200])
                    self._recover_from_bad_state()
                    return None
                # Le compte reel arrive dans le dernier morceau (x_groq.usage).
                usage = (obj.get("x_groq") or {}).get("usage") or obj.get("usage") or usage
                choix = (obj.get("choices") or [{}])[0]
                fin = choix.get("finish_reason") or fin
                delta = choix.get("delta") or {}
                piece = delta.get("content")
                if piece:
                    content_parts.append(piece)
                    try:
                        on_delta(piece)
                    except Exception:
                        pass
                for tc in (delta.get("tool_calls") or []):
                    idx = tc.get("index", 0)
                    acc = tool_acc.setdefault(idx, {"id": None,
                                                    "function": {"name": "", "arguments": ""}})
                    if tc.get("id"):
                        acc["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        acc["function"]["name"] = fn["name"]
                    if fn.get("arguments"):
                        acc["function"]["arguments"] += fn["arguments"]
            r.close()
            log.info(f"[LLM] Groq streaming ({time.time()-t0:.1f}s)")
            self._log_usage(usage)
            if not content_parts and not tool_acc:
                self._log_reponse_vide(fin)
            message = {"content": "".join(content_parts)}
            if tool_acc:
                message["tool_calls"] = [
                    {"id": v["id"] or f"call_{uuid.uuid4().hex[:8]}",
                     "type": "function", "function": v["function"]}
                    for _, v in sorted(tool_acc.items())
                ]
            return message
        except Exception as e:
            log.info(f"[LLM] Groq streaming erreur : {e}")
            return None

    def _call_ollama_stream(self, on_delta):
        try:
            t0 = time.time()
            r = requests.post(
                f"{self._ollama_url}/api/chat",
                json={
                    "model": self._ollama_model,
                    "messages": self._build_messages(for_ollama=True),
                    "tools": self._current_tools(),
                    "stream": True,
                },
                timeout=self._ollama_timeout, stream=True,
            )
            if r.status_code != 200:
                log.info(f"[LLM] Ollama HTTP {r.status_code} (streaming)")
                return None
            content_parts, tool_calls = [], None
            for raw in r.iter_lines():
                if not raw:
                    continue
                try:
                    obj = json.loads(raw.decode("utf-8", errors="replace"))
                except Exception:
                    continue
                msg = obj.get("message") or {}
                piece = msg.get("content")
                if piece:
                    content_parts.append(piece)
                    try:
                        on_delta(piece)
                    except Exception:
                        pass
                if msg.get("tool_calls"):
                    tool_calls = msg["tool_calls"]
                if obj.get("done"):
                    break
            r.close()
            log.info(f"[LLM] Ollama streaming ({time.time()-t0:.1f}s)")
            message = {"content": "".join(content_parts)}
            if tool_calls:
                message["tool_calls"] = tool_calls
            return message
        except requests.exceptions.ReadTimeout:
            self._note_ollama_slow()
            return None
        except Exception as e:
            log.info(f"[LLM] Ollama streaming erreur : {e}")
            return None

    # ------------------------------------------------------------------
    # Resume automatique de l'historique long
    # ------------------------------------------------------------------
    def _compress_history_if_needed(self):
        """Quand l'historique devient long, resume la partie ancienne en UN message
        plutot que de la tronquer betement. Sans risque : coupe a une frontiere 'user'
        (jamais au milieu d'une sequence outil) et ne touche a rien en cas d'echec."""
        if not self._summarize_history:
            return
        keep = max(self._max_turns, 4) * 4          # messages recents gardes verbatim
        if len(self._history) <= keep * 2:
            return
        cut = len(self._history) - keep
        while cut < len(self._history) and self._history[cut].get("role") != "user":
            cut += 1
        if cut <= 0 or cut >= len(self._history):
            return
        old = self._history[:cut]
        summary = self._summarize_messages(old)
        if not summary:
            return                                   # echec -> on garde tout tel quel
        self._history = ([{"role": "system",
                           "content": "Résumé des échanges précédents : " + summary}]
                         + self._history[cut:])
        log.info("[LLM] Historique long resume (%d messages condenses).", len(old))

    def _summarize_messages(self, msgs) -> str:
        """Demande au modele un resume court des messages donnes. '' si indisponible."""
        lignes = []
        for m in msgs:
            role = m.get("role")
            if role == "user":
                lignes.append("Utilisateur : " + (m.get("content") or ""))
            elif role == "assistant" and m.get("content"):
                lignes.append("Nova : " + m["content"])
            elif role == "tool":
                lignes.append(f"[outil {m.get('name', '')}] " + (m.get("content") or "")[:200])
        convo = "\n".join(l for l in lignes if l.strip())[:6000]
        if not convo:
            return ""
        prompt = [
            {"role": "system", "content": ("Resume en 2 a 4 phrases, en francais, les faits "
             "importants et le contexte de cette conversation, pour qu'un assistant garde le "
             "fil (preferences, sujets, actions faites). Pas d'introduction, juste le resume.")},
            {"role": "user", "content": convo},
        ]
        modele_resume = self._groq_model_fast or self._groq_model
        try:
            if self._use_groq and self._groq_key and not self._groq_rate_limited:
                r = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self._groq_key}"},
                    json={"model": modele_resume,
                          "messages": prompt, "temperature": 0.2, "max_tokens": 220,
                          **self._raisonnement_minimal(modele_resume)},
                    timeout=15,
                )
                if r.status_code == 200:
                    return r.json()["choices"][0]["message"]["content"].strip()
            if self._ollama_ok:
                r = requests.post(
                    f"{self._ollama_url}/api/chat",
                    json={"model": self._ollama_model, "messages": prompt, "stream": False},
                    timeout=30,
                )
                if r.status_code == 200:
                    return r.json()["message"]["content"].strip()
        except Exception as e:
            log.info(f"[LLM] Resume historique echoue : {e}")
        return ""