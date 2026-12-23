"""
Tests du chainage d'outils et de la memoire des actions (core/brain.py).

On ne lance aucun LLM ni aucun vrai outil : le registre d'outils et les appels
reseau sont remplaces par des doublures. Ces tests verrouillent le correctif :
  - l'historique GARDE la trace des outils (Nova se souvient de ses actions) ;
  - le chainage sequentiel fonctionne (etape 2 apres avoir vu l'etape 1) ;
  - un meme outil n'est pas rejoue en boucle ;
  - la serialisation Ollama ne contient plus aucun 'tool_calls'.
"""

import json as _json
import sys
import threading
import time
import types
import unittest
from unittest import mock

import _bootstrap  # noqa: F401


# --- Doublure du registre d'outils (evite pyautogui, sounddevice, etc.) -------
_EXECUTED = []


def _fake_execute_tool(name, args, vision_cfg=None):
    _EXECUTED.append((name, dict(args or {})))
    if name == "search_files":
        return "File found: C:\\Docs\\TD3.pdf"
    if name == "read_file":
        return "ligne 1\nligne 2\nligne 3"
    return f"[{name} ok]"


def _install_fake_registry():
    mod = types.ModuleType("core.tools.registry")
    mod.TOOL_SCHEMAS = [
        {"type": "function", "function": {"name": n, "description": n,
                                          "parameters": {"type": "object", "properties": {}}}}
        for n in ("open_app", "type_text", "search_files", "open_file", "read_file")
    ]
    mod.is_destructive = lambda name, args: False
    mod.execute_tool = _fake_execute_tool
    sys.modules["core.tools.registry"] = mod


_install_fake_registry()

from core.brain import Brain  # noqa: E402  (import apres la doublure)

# On retire la doublure de sys.modules AUSSITOT brain importe. brain.py fait
# `from core.tools.registry import TOOL_SCHEMAS, is_destructive, execute_tool` :
# il tient les OBJETS de la doublure, pas le module, donc la retirer ici ne
# change rien pour les tests de ce fichier.
# Sans cette ligne, la doublure survivait au fichier : unittest importe TOUS les
# modules de test avant d'en executer un seul, et test_registry (importe apres,
# ordre alphabetique) recevait un registre a 5 outils. Ses 5 tests se sautaient
# alors en accusant pyautogui — dont test_non_regression_schemas, qui est le
# garde-fou des schemas d'outils. Verrouille par TestPasDePollution, en bas.
sys.modules.pop("core.tools.registry", None)

# FILET DE SÉCURITÉ, indépendant de l'ordre d'import. Si un autre module de test
# a importé core.brain AVANT ce fichier, brain tient les VRAIS outils et la
# doublure ci-dessus ne sert à rien : ces tests exécutaient alors open_app,
# type_text("bonjour")... sur le PC de l'utilisateur. C'est arrivé : un test
# d'agent.py, premier par ordre alphabétique, a ouvert 4 Bloc-notes et Chrome.
# On remplace donc les noms DANS core.brain, là où Brain les lit à l'appel.
import core.brain as _module_brain  # noqa: E402
_module_brain.execute_tool = _fake_execute_tool
_module_brain.is_destructive = lambda name, args: False
_module_brain.TOOL_SCHEMAS = [
    {"type": "function", "function": {"name": n, "description": n,
                                      "parameters": {"type": "object", "properties": {}}}}
    for n in ("open_app", "type_text", "search_files", "open_file", "read_file")
]


def _make_brain(**over):
    """Brain sans reseau ni embeddings, avec une file de reponses LLM scriptees."""
    cfg = {"mode": "groq", "groq_api_key": "x", "tool_selection": "all",
           "context_awareness": False, "summarize_history": False,
           "max_history_turns": 0, "confirm_destructive": False}
    cfg.update(over)
    b = Brain.__new__(Brain)
    # Initialisation minimale (on evite __init__ qui teste Ollama sur le reseau)
    b._system_prompt = "sys"
    b._mode = "groq"
    b._history = []
    b._max_iter = cfg.get("max_tool_iterations", 5)
    b._chain_actions = cfg.get("chain_actions", True)
    b._conclure_outils_finaux = cfg.get("conclure_outils_finaux", True)
    b._max_turns = cfg["max_history_turns"]
    b._confirm_destructive = cfg["confirm_destructive"]
    b._summarize_history = False
    b._tool_selection = "all"
    b._tool_topk = 18
    b._context_awareness = False
    b._confirm = lambda desc: True
    b._on_tool = None
    b._vision_cfg = {}
    b._embed_model = None
    b._tool_vecs = None
    b._emb_schemas = None
    b._groq_rate_limited = False
    b._groq_rate_limited_at = 0.0
    b._use_groq, b._use_ollama, b._ollama_ok = True, False, False
    b._groq_key = "x"
    b._max_llm_calls = cfg.get("max_llm_calls_per_turn", 99)
    b._ollama_slow_until = 0.0
    b._ollama_timeout = 45
    b._groq_retry_after = 0
    b._system_prompt_court = "court"
    return b


def _script(brain, responses):
    """Fait renvoyer a _call_llm les messages donnes, l'un apres l'autre."""
    queue = list(responses)
    brain._call_llm = lambda: queue.pop(0) if queue else {"content": "Fini."}
    return brain


def _tool_call(_nom, **args):
    """Fabrique un message LLM contenant un appel d'outil."""
    import json
    return {"content": "", "tool_calls": [
        {"id": f"c_{_nom}", "type": "function",
         "function": {"name": _nom, "arguments": json.dumps(args)}}]}


class TestMemoireDesActions(unittest.TestCase):
    def setUp(self):
        _EXECUTED.clear()

    def test_historique_garde_la_trace_de_l_outil(self):
        """Le coeur du correctif : la sequence outil ne doit PLUS etre effacee."""
        b = _script(_make_brain(), [_tool_call("open_app", name="chrome"),
                                    {"content": "C'est fait."}])
        b.chat("ouvre chrome")

        roles = [m["role"] for m in b._history]
        self.assertIn("tool", roles, "le resultat de l'outil a disparu de l'historique")
        outils = [m for m in b._history if m["role"] == "tool"]
        self.assertEqual(outils[0]["name"], "open_app")
        # Les arguments doivent rester visibles pour le modele
        appels = [m for m in b._history if m.get("tool_calls")]
        self.assertIn("chrome", appels[0]["tool_calls"][0]["function"]["arguments"])

    def test_rappel_d_une_action_precedente(self):
        """« rouvre le fichier de tout a l'heure » : le chemin est encore la."""
        b = _script(_make_brain(), [_tool_call("search_files", query="TD3.pdf"),
                                    {"content": "J'ai ouvert TD3.pdf."}])
        b.chat("ouvre TD3")
        trace = "\n".join(m.get("content") or "" for m in b._history)
        self.assertIn("TD3.pdf", trace)
        self.assertIn(("open_file", {"path": "C:\\Docs\\TD3.pdf"}), _EXECUTED)


class TestChainageSequentiel(unittest.TestCase):
    def setUp(self):
        _EXECUTED.clear()

    def test_deux_etapes_dependantes(self):
        """Etape 2 emise APRES avoir vu le resultat de l'etape 1."""
        b = _script(_make_brain(), [
            _tool_call("open_app", name="bloc-notes"),
            _tool_call("type_text", text="bonjour"),
            {"content": "C'est écrit."},
        ])
        out = b.chat("ouvre le bloc-notes et écris bonjour")
        self.assertEqual([n for n, _ in _EXECUTED], ["open_app", "type_text"])
        self.assertEqual(out, "C'est écrit.")

    def test_raccourci_si_chain_actions_false(self):
        """chain_actions: false garde l'ancien comportement (1 seul tour)."""
        b = _script(_make_brain(chain_actions=False),
                    [_tool_call("open_app", name="chrome"), {"content": "jamais atteint"}])
        out = b.chat("ouvre chrome")
        self.assertEqual(out, "[open_app ok]")
        self.assertEqual([n for n, _ in _EXECUTED], ["open_app"])
        # meme en mode raccourci, la trace reste dans l'historique
        self.assertIn("tool", [m["role"] for m in b._history])

    def test_meme_outil_non_rejoue(self):
        """Un modele qui reboucle sur le meme appel ne doit l'executer qu'une fois."""
        b = _script(_make_brain(), [_tool_call("open_app", name="chrome"),
                                    _tool_call("open_app", name="chrome"),
                                    {"content": "Chrome est ouvert."}])
        b.chat("ouvre chrome")
        self.assertEqual([n for n, _ in _EXECUTED].count("open_app"), 1)

    def test_boucle_bornee(self):
        """Si le modele n'arrete jamais, on sort proprement avec une phrase utile."""
        import json
        calls = [{"content": "", "tool_calls": [
            {"id": f"c{i}", "type": "function",
             "function": {"name": "open_app", "arguments": json.dumps({"name": f"app{i}"})}}]}
            for i in range(20)]
        b = _script(_make_brain(max_tool_iterations=3), calls)
        out = b.chat("ouvre tout")
        self.assertTrue(out)
        self.assertLessEqual(len([n for n, _ in _EXECUTED]), 3)


class TestSerialisationOllama(unittest.TestCase):
    def test_aucun_tool_calls_pour_ollama(self):
        """Ollama renvoie HTTP 400 s'il voit un champ tool_calls : il ne doit
        plus en rester un seul apres aplatissement — mais la trace, si."""
        b = _script(_make_brain(), [_tool_call("open_app", name="chrome"),
                                    {"content": "C'est fait."}])
        b.chat("ouvre chrome")

        msgs = b._build_messages(for_ollama=True)
        self.assertFalse(any("tool_calls" in m for m in msgs))
        self.assertFalse(any(m.get("role") == "tool" for m in msgs))
        trace = "\n".join(m["content"] for m in msgs)
        self.assertIn("open_app", trace)
        self.assertIn("chrome", trace)

    def test_groq_garde_le_format_standard(self):
        b = _script(_make_brain(), [_tool_call("open_app", name="chrome"),
                                    {"content": "C'est fait."}])
        b.chat("ouvre chrome")
        msgs = b._build_messages()
        self.assertTrue(any("tool_calls" in m for m in msgs))
        self.assertTrue(any(m.get("role") == "tool" for m in msgs))


class TestNoteExchange(unittest.TestCase):
    def test_routeur_local_enregistre_dans_l_historique(self):
        b = _make_brain()
        b.note_exchange("quelle heure est-il ?", "Il est 14 heures.")
        self.assertEqual([m["role"] for m in b._history], ["user", "assistant"])
        self.assertIn("14 heures", b._history[1]["content"])

    def test_message_vide_ignore(self):
        b = _make_brain()
        b.note_exchange("", "quelque chose")
        self.assertEqual(b._history, [])


class TestTroncatureHistorique(unittest.TestCase):
    def test_resultat_long_tronque_dans_la_trace(self):
        from core.brain import HISTORY_TOOL_RESULT_MAX
        b = _make_brain()
        b._record_tool_result("id", "read_file", "x" * (HISTORY_TOOL_RESULT_MAX + 500))
        self.assertLess(len(b._history[0]["content"]), HISTORY_TOOL_RESULT_MAX + 100)


class TestFormatHistoriqueValide(unittest.TestCase):
    """Contrat OpenAI/Groq : chaque message 'tool' doit suivre l'assistant qui
    l'a demandé, sans message intercalé — sinon HTTP 400 au tour suivant."""

    def setUp(self):
        _EXECUTED.clear()

    @staticmethod
    def _verifie(history):
        attendus = []
        for m in history:
            role = m.get("role")
            if role == "assistant" and m.get("tool_calls"):
                assert not attendus, f"appels sans reponse avant un nouvel assistant : {attendus}"
                attendus = [tc["id"] for tc in m["tool_calls"]]
            elif role == "tool":
                assert m["tool_call_id"] in attendus, \
                    f"resultat orphelin : {m['tool_call_id']} (attendus {attendus})"
                attendus.remove(m["tool_call_id"])
            elif role in ("user", "assistant", "system"):
                assert not attendus, f"appels sans reponse avant {role} : {attendus}"
        assert not attendus, f"appels sans reponse en fin d'historique : {attendus}"

    def test_batch_multiple_avec_auto_open(self):
        """search_files + un autre outil dans le MEME message : l'ouverture
        automatique ne doit pas s'intercaler entre l'assistant et ses résultats."""
        import json
        message = {"content": "", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "search_files", "arguments": json.dumps({"query": "TD3.pdf"})}},
            {"id": "c2", "type": "function",
             "function": {"name": "open_app", "arguments": json.dumps({"name": "chrome"})}},
        ]}
        b = _script(_make_brain(), [message, {"content": "C'est fait."}])
        b.chat("ouvre TD3 et lance chrome")
        self._verifie(b._history)
        self.assertIn("open_file", [n for n, _ in _EXECUTED])

    def test_refus_de_confirmation(self):
        b = _make_brain(confirm_destructive=True)
        b._confirm = lambda desc: False
        import core.brain as bm
        bm.is_destructive = lambda name, args: name == "open_app"
        try:
            _script(b, [_tool_call("open_app", name="chrome"), {"content": "Annulé."}])
            b.chat("ouvre chrome")
            self._verifie(b._history)
            self.assertEqual(_EXECUTED, [])
        finally:
            bm.is_destructive = lambda name, args: False

    def test_enchainement_simple(self):
        b = _script(_make_brain(), [_tool_call("open_app", name="bloc-notes"),
                                    _tool_call("type_text", text="salut"),
                                    {"content": "Fait."}])
        b.chat("ouvre le bloc-notes et écris salut")
        self._verifie(b._history)


class TestTraceNonRecopiee(unittest.TestCase):
    """Ollama recopiait la trace interne dans sa réponse : Nova a dit à voix
    haute « [action] type_text({"text": "Bonjour"}) -> J'ai écrit... »."""

    def test_echo_action_nettoye(self):
        brut = '[action] type_text({"text": "Bonjour"}) -> J\'ai écrit "Bonjour".'
        self.assertEqual(Brain._sanitize_reply(brut), 'J\'ai écrit "Bonjour".')

    def test_echo_observation_nettoye(self):
        brut = ('[OBSERVATION INTERNE — ne jamais recopier] outil open_app '
                '{"name":"chrome"} — résultat : J\'ai ouvert chrome.')
        self.assertEqual(Brain._sanitize_reply(brut), "J'ai ouvert chrome.")

    def test_reponse_normale_intacte(self):
        for phrase in ("C'est fait, j'ai ouvert le bloc-notes.",
                       "Il est 14 heures.",
                       "Voici les [détails] : trois points."):
            self.assertEqual(Brain._sanitize_reply(phrase), phrase)

    def test_applique_dans_chat(self):
        b = _script(_make_brain(), [{"content": "[action] open_app -> C'est ouvert."}])
        self.assertEqual(b.chat("ouvre chrome"), "C'est ouvert.")

    def test_observation_en_role_system_pour_ollama(self):
        """Le résultat d'outil ne doit PAS ressembler à une réponse d'assistant."""
        b = _script(_make_brain(), [_tool_call("open_app", name="chrome"),
                                    {"content": "C'est fait."}])
        b.chat("ouvre chrome")
        msgs = b._build_messages(for_ollama=True)
        obs = [m for m in msgs if "open_app" in (m.get("content") or "")
               and m is not msgs[0]]
        self.assertTrue(obs, "l'observation a disparu")
        self.assertEqual(obs[0]["role"], "system")


class TestRegimeTokens(unittest.TestCase):
    """Le palier gratuit Groq plafonne à 6 000 tokens/minute : les tours de
    relance ne doivent pas renvoyer le catalogue complet."""

    def test_relance_limitee_au_noyau(self):
        from core.brain import CORE_TOOLS
        b = _make_brain()
        b._tool_selection = "smart"
        b._tools_core_only = True
        noms = {s["function"]["name"] for s in b._current_tools()}
        self.assertTrue(noms <= set(CORE_TOOLS) or not noms,
                        f"outils hors noyau sur une relance : {noms - set(CORE_TOOLS)}")

    def test_premier_appel_non_limite(self):
        b = _make_brain()
        b._tools_core_only = False
        self.assertGreaterEqual(len(b._current_tools()), 1)

    def test_drapeau_pose_par_la_boucle(self):
        """iteration 0 -> catalogue complet ; iterations suivantes -> noyau."""
        vus = []
        b = _make_brain()
        script = [_tool_call("open_app", name="chrome"), {"content": "Fait."}]
        file = list(script)

        def faux_appel():
            vus.append(b._tools_core_only)
            return file.pop(0)

        b._call_llm = faux_appel
        b.chat("ouvre chrome")
        self.assertEqual(vus, [False, True])


class TestBudgetAppels(unittest.TestCase):
    """Un appel supplementaire juste pour faire dire « c'est fait » coute une
    requete entiere. Scenario reel (nova.log du 18 aout) : les deux actions
    avaient reussi, le 3e appel a heurte le quota Groq et Nova a repondu
    « je n'arrive pas a joindre le modele »."""

    def setUp(self):
        _EXECUTED.clear()

    def test_deux_etapes_sans_troisieme_appel(self):
        appels = [0]
        b = _make_brain(max_llm_calls_per_turn=2)
        file = [_tool_call("open_app", name="bloc-notes"),
                _tool_call("type_text", text="bonjour"),
                {"content": "JAMAIS ATTEINT"}]

        def compte():
            appels[0] += 1
            return file.pop(0)

        b._call_llm = compte
        out = b.chat("ouvre le bloc-notes et écris bonjour")
        self.assertEqual(appels[0], 2, "un 3e appel a ete depense pour rien")
        self.assertEqual([n for n, _ in _EXECUTED], ["open_app", "type_text"])
        self.assertIn("open_app ok", out)
        self.assertIn("type_text ok", out)

    def test_modele_injoignable_apres_action(self):
        """Les actions ont abouti : Nova doit dire ce qu'elle a fait, pas une erreur."""
        b = _make_brain()
        file = [_tool_call("open_app", name="chrome"), None]   # None = plus de modele
        b._call_llm = lambda: file.pop(0)
        out = b.chat("ouvre chrome")
        self.assertIn("open_app ok", out)
        self.assertNotIn("can't reach the model", out)

    def test_erreur_reelle_si_rien_n_a_ete_fait(self):
        """Sans action executee, l'erreur doit rester une erreur."""
        b = _make_brain()
        b._call_llm = lambda: None
        b._groq_key = ""
        b._ollama_ok = False
        out = b.chat("bonjour")
        self.assertTrue("model" in out or "limit" in out, out)

    def test_conclusion_sans_doublon(self):
        b = _make_brain()
        self.assertEqual(b._conclude(["C'est fait.", "C'est fait.", "Et voilà."]),
                         "C'est fait. Et voilà.")


class TestResumeHistorique(unittest.TestCase):
    """Scenario reel (octobre 2026) : groq_model_fast valait llama-3.1-8b-instant,
    retire par Groq. Le resume de l'historique long recevait un 404 et echouait
    sans bruit. Remplace par qwen/qwen3.8-27b : on lui coupe la reflexion,
    prise sur les 220 tokens du resume."""

    def _resume(self, modele_rapide):
        from unittest import mock
        b = _make_brain()
        b._groq_model, b._groq_model_fast = "openai/gpt-oss-120b", modele_rapide
        b._ollama_ok = False
        envoye = {}

        class _Rep:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": "Résumé."}}]}

        def _post(url, json=None, **k):
            envoye.update(json)
            return _Rep()

        with mock.patch.object(_module_brain.requests, "post", side_effect=_post):
            texte = b._summarize_messages([{"role": "user", "content": "météo demain ?"}])
        return texte, envoye

    def test_qwen_sans_reflexion(self):
        texte, envoye = self._resume("qwen/qwen3.8-27b")
        self.assertEqual(texte, "Résumé.")
        self.assertEqual(envoye["model"], "qwen/qwen3.8-27b")
        self.assertEqual(envoye.get("reasoning_effort"), "none")

    def test_gpt_oss_jamais_none(self):
        """gpt-oss refuse « none » (HTTP 400, verifie en direct)."""
        _, envoye = self._resume("")          # vide = modele principal gpt-oss
        self.assertEqual(envoye["model"], "openai/gpt-oss-120b")
        self.assertEqual(envoye.get("reasoning_effort"), "low")


class _FluxGroq:
    """Doublure d'une reponse HTTP streamee par Groq."""

    def __init__(self, morceaux):
        import json
        self.status_code = 200
        self._lignes = [b"data: " + json.dumps(m).encode() for m in morceaux] + [b"data: [DONE]"]

    def iter_lines(self):
        return iter(self._lignes)

    def close(self):
        pass


class _ModeleEmbFactice:
    """SentenceTransformer factice : note ses appels, encode en vecteurs fixes."""
    appels = []
    echoue_hors_ligne = False

    def __init__(self, nom, **kw):
        _ModeleEmbFactice.appels.append(kw)
        if kw.get("local_files_only") and _ModeleEmbFactice.echoue_hors_ligne:
            raise OSError("pas en cache")

    def encode(self, textes, normalize_embeddings=True):
        import numpy as np
        return np.ones((len(textes), 4), dtype="float32")


class TestDemarrageEmbeddings(unittest.TestCase):
    """Scenario reel (nova.log, 18:44:55 -> 18:45:18) : 23 s de demarrage pour
    les seuls embeddings, dont 17 s d'`import sentence_transformers` et ~6 s de
    requetes HuggingFace — alors que le modele est deja sur le disque."""

    def setUp(self):
        _ModeleEmbFactice.appels = []
        _ModeleEmbFactice.echoue_hors_ligne = False

    def _faux_module(self):
        # numpy importe AVANT le patch : sinon patch.dict le retire de
        # sys.modules en sortie, et numpy refuse d'etre recharge ensuite
        # (« cannot load module more than once per process »).
        import numpy  # noqa: F401
        mod = types.ModuleType("sentence_transformers")
        mod.SentenceTransformer = _ModeleEmbFactice
        return mock.patch.dict(sys.modules, {"sentence_transformers": mod})

    def test_le_demarrage_n_attend_pas_les_embeddings(self):
        lent = threading.Event()

        def _init_lent(self_brain):
            lent.wait(5)                    # simule les ~20 s de chargement

        # Le patch reste actif jusqu'a la fin du thread de chargement : sinon il
        # lancerait le VRAI chargement (17 s) au milieu des tests suivants.
        with mock.patch.object(Brain, "_init_embeddings", _init_lent):
            t0 = time.time()
            b = Brain({"mode": "groq", "groq_api_key": "x", "tool_selection": "embedding"})
            duree = time.time() - t0
            lent.set()
            pret = getattr(b, "_embed_pret", None)
            if pret is not None:
                pret.wait(5)
        self.assertLess(duree, 2, f"Brain() a bloque {duree:.1f} s sur les embeddings")

    def test_le_premier_choix_attend_la_fin_du_chargement(self):
        b = _make_brain()
        b._tool_selection, b._tool_topk = "embedding", 1
        b._embed_pret = threading.Event()

        def _fin_du_chargement():
            import numpy as np
            time.sleep(0.2)
            b._emb_schemas = list(_module_brain.TOOL_SCHEMAS)
            b._tool_vecs = np.ones((len(b._emb_schemas), 4), dtype="float32")
            b._embed_model = _ModeleEmbFactice("m")
            b._embed_pret.set()

        threading.Thread(target=_fin_du_chargement).start()
        # Noyau reduit : avec 5 faux outils, _select_tools renverrait tout
        # d'emblee sans jamais passer par la selection semantique.
        with mock.patch.object(_module_brain, "CORE_TOOLS", {"open_app"}), \
                mock.patch.object(Brain, "_tokens",
                                  side_effect=AssertionError("repli mots-cles")):
            outils = b._select_tools("ouvre le fichier")
        self.assertEqual(len(outils), 2, "noyau + 1 outil choisi par embeddings")

    def test_repli_mots_cles_si_trop_long(self):
        b = _make_brain()
        b._tool_selection, b._tool_topk = "embedding", 1
        b._embed_pret = threading.Event()             # jamais pret
        with mock.patch.object(_module_brain, "CORE_TOOLS", {"open_app"}), \
                mock.patch.object(Brain, "ATTENTE_EMBEDDINGS_S", 0.05, create=True), \
                self.assertLogs("core.brain", level="INFO") as journal:
            self.assertTrue(b._select_tools("lis le fichier"))
        self.assertTrue(any("mots-cles pour cette fois" in l for l in journal.output),
                        journal.output)

    def test_modele_lu_depuis_le_disque_sans_reseau(self):
        b = _make_brain()
        b._tool_selection = "embedding"
        b._load_tool_vectors = lambda textes: None
        b._save_tool_vectors = lambda textes, v: None
        with self._faux_module():
            b._init_embeddings()
        self.assertEqual(_ModeleEmbFactice.appels, [{"local_files_only": True}])
        self.assertIsNotNone(b._tool_vecs)

    def test_premier_lancement_telecharge(self):
        """Modele absent du disque : on retombe sur le telechargement."""
        _ModeleEmbFactice.echoue_hors_ligne = True
        b = _make_brain()
        b._tool_selection = "embedding"
        b._load_tool_vectors = lambda textes: None
        b._save_tool_vectors = lambda textes, v: None
        with self._faux_module():
            b._init_embeddings()
        self.assertEqual(_ModeleEmbFactice.appels, [{"local_files_only": True}, {}])
        self.assertIsNotNone(b._embed_model)


class TestAppelRejetePourUnNull(unittest.TestCase):
    """Scenario reel : « Ouvre TD3.pdf ». gpt-oss appelle search_files avec
    folder: null ; Groq rejette l'appel (tool_use_failed). En streaming, le
    rejet arrive DANS le flux apres un HTTP 200, et Nova l'ignorait : reponse
    vide, 3 fois sur 3 (verifie en direct, 12 outils, temperature 0,3)."""

    ERREUR = {"message": "Tool call validation failed: parameters for tool search_files did "
                         "not match schema: errors: [`/folder`: expected string, but got null]",
              "type": "invalid_request_error", "code": "tool_use_failed",
              "failed_generation": '{"name": "search_files", "arguments": '
                                   '{"folder":null,"query":"TD3.pdf"}}',
              "status_code": 400}

    def _brain(self):
        b = _make_brain()
        b._groq_model, b._groq_reasoning_effort = "openai/gpt-oss-120b", "low"
        b._build_messages = lambda: [{"role": "user", "content": "Ouvre TD3.pdf"}]
        b._current_tools = lambda: []
        b._log_taille_requete = lambda m, o: None
        return b

    def test_streaming_rejoue_l_appel_sans_le_null(self):
        import json
        flux = _FluxGroq([{"choices": [{"delta": {"role": "assistant", "content": ""}}]},
                          {"error": self.ERREUR}])
        with mock.patch.object(_module_brain.requests, "post", return_value=flux):
            msg = self._brain()._call_groq_stream(lambda p: None)
        appel = msg["tool_calls"][0]["function"]
        self.assertEqual(appel["name"], "search_files")
        self.assertEqual(json.loads(appel["arguments"]), {"query": "TD3.pdf"})

    def test_appel_simple_sans_requete_de_plus(self):
        import json

        class _Rep:
            status_code = 400
            text = _json.dumps({"error": TestAppelRejetePourUnNull.ERREUR})

            def json(self):
                return _json.loads(self.text)

        with mock.patch.object(_module_brain.requests, "post", return_value=_Rep()) as post:
            msg = self._brain()._call_groq()
        self.assertEqual(post.call_count, 1, "pas de nouvel essai a temperature plus haute")
        self.assertEqual(msg["tool_calls"][0]["function"]["name"], "search_files")

    def test_autre_erreur_dans_le_flux_n_est_plus_silencieuse(self):
        flux = _FluxGroq([{"error": {"message": "Internal error", "code": "server_error"}}])
        with mock.patch.object(_module_brain.requests, "post", return_value=flux), \
                self.assertLogs("core.brain", level="INFO") as journal:
            msg = self._brain()._call_groq_stream(lambda p: None)
        self.assertIsNone(msg)
        self.assertTrue(any("erreur dans le flux" in l for l in journal.output), journal.output)

    def test_rejet_d_une_autre_nature_pas_rejoue(self):
        """Un mauvais TYPE n'est pas un simple null : on ne devine pas."""
        erreur = dict(self.ERREUR, message="parameters did not match schema: expected integer, "
                                           "but got string")
        self.assertIsNone(_module_brain.Brain._appel_depuis_echec(erreur))


class TestContratAutoOuverture(unittest.TestCase):
    """« Ouvre TD3.pdf » : files_tool renvoie « File found: ... » depuis sa
    traduction, brain attendait encore « Fichier trouvé : ... ». L'ouverture
    automatique ne partait plus, et la doublure de ce fichier, restee en
    francais, gardait le test vert. On branche donc ici le VRAI outil."""

    def setUp(self):
        import os
        import tempfile
        from core.tools import files_tool
        self.ft = files_tool
        self.dossier = os.path.realpath(tempfile.mkdtemp(prefix="nova_contrat_"))
        self.unique = os.path.join(self.dossier, "rapport.pdf")
        for nom in ("rapport.pdf", "TD3.pdf", os.path.join("sous", "TD3.pdf")):
            chemin = os.path.join(self.dossier, nom)
            os.makedirs(os.path.dirname(chemin), exist_ok=True)
            with open(chemin, "w", encoding="utf-8") as f:
                f.write("x")
        files_tool.configure(read_dirs=[self.dossier], write_dirs=[])

    def test_fichier_unique(self):
        import os
        chemin = Brain._autoopen_path(self.ft.search_files("rapport.pdf"))
        self.assertIsNotNone(chemin, "l'ouverture automatique ne part plus")
        self.assertEqual(os.path.normcase(chemin), os.path.normcase(self.unique))

    def test_homonymes_premier_exact(self):
        chemin = Brain._autoopen_path(self.ft.search_files("TD3.pdf"))
        self.assertTrue(chemin and chemin.endswith("TD3.pdf"), chemin)

    def test_ouverture_ratee_jamais_annoncee_comme_reussie(self):
        """Nova disait « I opened X » sans regarder ce que open_file repondait."""
        def _outils(nom, args, vision_cfg=None):
            return ("File found: C:\\Prive\\X.pdf" if nom == "search_files"
                    else "Access denied: C:\\Prive\\X.pdf is outside the allowed folders.")
        b = _script(_make_brain(max_llm_calls_per_turn=1),
                    [_tool_call("search_files", query="X.pdf")])
        with mock.patch.object(_module_brain, "execute_tool", side_effect=_outils):
            dit = b.chat("ouvre X")
        self.assertIn("Access denied", dit)
        self.assertNotIn("opened", dit.lower())

    def test_fichier_disparu_dit_en_anglais(self):
        """L'index a quelques minutes de retard : un fichier efface entre-temps
        est « trouve » puis introuvable, et cette phrase-la est prononcee."""
        import os
        dit = self.ft.open_file(os.path.join(self.dossier, "efface.pdf"))
        self.assertTrue(dit.startswith("File not found"), dit)


class TestConfirmationDitQuoi(unittest.TestCase):
    """« That action is sensitive. Do you confirm? » ne disait ni l'action ni le
    destinataire : on pouvait accepter un mail parti vers la mauvaise personne."""

    def _demande(self, nom, **args):
        demandes = []
        b = _script(_make_brain(confirm_destructive=True),
                    [_tool_call(nom, **args), {"content": "Cancelled."}])
        b._confirm = lambda desc: demandes.append(desc) or False
        with mock.patch.object(_module_brain, "is_destructive", lambda n, a: True):
            b.chat("vas-y")
        return demandes[0]

    def test_mail_nomme_le_destinataire_et_l_objet(self):
        dit = self._demande("send_email", to="Paul", subject="Samedi", body="Salut")
        self.assertIn("Paul", dit)
        self.assertIn("Samedi", dit)

    def test_application_fermee_nommee(self):
        self.assertEqual(self._demande("close_app", name="chrome"), "Close chrome")

    def test_outil_inconnu_reste_nomme(self):
        self.assertEqual(self._demande("format_disk"), "Run format disk")


class TestRepondreALaQuestionPosee(unittest.TestCase):
    """« Où est mon TD3 ? » ouvrait le fichier ; « dans combien de jours est
    Noël ? » ne donnait que la date du jour, sans faire le calcul."""

    def test_ou_est_mon_fichier_n_ouvre_rien(self):
        for phrase in ("Où est rangé mon TD3 ?", "Est-ce que j'ai un fichier TD3 ?"):
            with self.subTest(phrase):
                _EXECUTED.clear()
                b = _script(_make_brain(), [_tool_call("search_files", query="TD3"),
                                            {"content": "It's in your Docs folder."}])
                self.assertEqual(b.chat(phrase), "It's in your Docs folder.")
                self.assertEqual([n for n, _ in _EXECUTED], ["search_files"])

    def test_demander_l_ouverture_ouvre_toujours(self):
        for phrase in ("Ouvre TD3.pdf", "Tu peux rouvrir mon TD3 ?", "Affiche-moi le TD3."):
            with self.subTest(phrase):
                _EXECUTED.clear()
                _script(_make_brain(), [_tool_call("search_files", query="TD3"),
                                        {"content": "Done."}]).chat(phrase)
                self.assertIn("open_file", [n for n, _ in _EXECUTED])

    def test_la_date_sert_au_calcul(self):
        b = _script(_make_brain(), [_tool_call("get_datetime"),
                                    {"content": "Christmas is in two days."}])
        self.assertEqual(b.chat("Dans combien de jours est Noël ?"), "Christmas is in two days.")


class TestDemandeMultiple(unittest.TestCase):
    """Phrase reelle (nova.log, 25/10, 18:13:04) : gpt-oss appelle get_weather
    pour Lyon, puis, au message SUIVANT, pour Villeurbanne. Conclure des le
    premier outil a phrase finale (A3) perdait la deuxieme ville."""

    def setUp(self):
        _EXECUTED.clear()

    def _joue(self, phrase, *messages):
        b = _script(_make_brain(), list(messages))
        b.chat(phrase)
        return [nom for nom, _ in _EXECUTED]

    def test_deux_villes(self):
        faits = self._joue("est-ce que tu peux me dire la météo demain à Lyon et Villeurbanne ?",
                           _tool_call("get_weather", city="Lyon"),
                           _tool_call("get_weather", city="Villeurbanne"),
                           {"content": "Both cities."})
        self.assertEqual(faits, ["get_weather", "get_weather"])

    def test_minuteur_puis_application(self):
        faits = self._joue("mets un minuteur de 10 minutes puis ouvre le bloc-notes",
                           _tool_call("set_timer", seconds=600),
                           _tool_call("open_app", name="notepad"),
                           {"content": "Done."})
        self.assertEqual(faits, ["set_timer", "open_app"])

    def test_demande_simple_garde_l_economie(self):
        """« Quelle météo demain à Lyon ? » : un seul appel au modele."""
        b = _make_brain()
        appels = []
        b._call_llm = lambda: appels.append(1) or _tool_call("get_weather", city="Lyon")
        b.chat("Quelle météo il va faire demain à Lyon ?")
        self.assertEqual(len(appels), 1)

    def test_sans_mot_de_liaison(self):
        """Whisper met un point ou une virgule la ou tu fais une petite pause."""
        for phrase in ("Mets un minuteur de dix minutes. Ouvre le bloc-notes.",
                       "Mets un minuteur de dix minutes, ouvre le bloc-notes.",
                       "Baisse le son pendant que tu ouvres le bloc-notes."):
            with self.subTest(phrase):
                _EXECUTED.clear()
                faits = self._joue(phrase, _tool_call("set_timer", seconds=600),
                                   _tool_call("open_app", name="bloc-notes"), {"content": "Done."})
                self.assertEqual(faits, ["set_timer", "open_app"])

    def test_phrases_reelles_simples_gardent_l_economie(self):
        for phrase, appel in (
                ("Mets un minuteur d'une heure et demie.", _tool_call("set_timer", seconds=5400)),
                ("Mets mes coups de cœur.", _tool_call("deezer_control", type="favorites")),
                ("Ravi de te revoir aussi, est-ce que tu peux baisser la luminosité ?",
                 _tool_call("screen_brightness", action="down")),
                ("Attends, est-ce que tu peux mettre la luminosité à 80% ?",
                 _tool_call("screen_brightness", level=80))):
            with self.subTest(phrase):
                b, appels = _make_brain(), []
                b._call_llm = lambda: appels.append(1) or appel
                b.chat(phrase)
                self.assertEqual(len(appels), 1)

    def test_la_relance_propose_les_outils_hors_noyau(self):
        """« Ouvre le bloc-notes et mets un minuteur » : a la relance, set_timer
        avait disparu du catalogue. L'ordre des deux actions decidait du resultat."""
        vus = []
        schemas = _module_brain.TOOL_SCHEMAS + [
            {"type": "function", "function": {"name": "set_timer", "description": "minuteur"}}]
        for phrase in ("ouvre le bloc-notes et mets un minuteur", "ouvre le bloc-notes"):
            b = _make_brain()
            suite = iter([_tool_call("open_app", name="bloc-notes"), {"content": "Done."}])

            def _appel(b=b, suite=suite):
                vus.append("set_timer" in {s["function"]["name"] for s in b._current_tools()})
                return next(suite)
            b._call_llm = _appel
            with mock.patch.object(_module_brain, "TOOL_SCHEMAS", schemas):
                b.chat(phrase)
        # demande double : propose aux deux appels ; simple : relance economique
        self.assertEqual(vus, [True, True, True, False])

    def test_et_dans_un_nom_propre_n_est_pas_une_demande(self):
        """« Bigflo et Oli » (nova.log, 25/10) : le « et » est dans l'argument."""
        b = _make_brain()
        appels = []
        b._call_llm = lambda: appels.append(1) or _tool_call(
            "deezer_control", query="Picasso Bigflo et Oli", type="track")
        b.chat("Mets Picasso de Bigflo et Oli")
        self.assertEqual(len(appels), 1)


class TestPromptSysteme(unittest.TestCase):
    """Le prompt systeme a ete raccourci (1 676 -> 924 tokens, mesure Groq) et
    passe en anglais. Chaque regle ci-dessous a corrige un bug reel : un futur
    raccourcissement ne doit en perdre aucune."""

    def setUp(self):
        self.p = _module_brain.SYSTEM_PROMPT_TEMPLATE.format(name="Nova")
        self.r = _module_brain.RELANCE_PROMPT_TEMPLATE.format(name="Nova")

    def test_regles_payees_par_des_bugs(self):
        for regle in ("ALWAYS answer in ENGLISH",        # sortie anglaise (voix anglaise)
                      "NEVER open_app for a file",       # open_app sur TD3.pdf
                      "search_files, then open_file",
                      "Never read paths aloud",
                      "open_url, never open_app",        # « ouvre youtube » ouvrait une appli
                      "call NO",                         # demande coupee : ne pas deviner
                      "ONLY when explicitly asked",      # analyze_screen sur une phrase vague
                      "needs a NAME",                    # note nommee par son contenu
                      "list_timers",                     # minuteur recree au lieu d'etre lu
                      "starting with FAILED",            # open_app pretendait avoir reussi
                      "Never claim an action",
                      "[OBSERVATION INTERNE]",           # trace recopiee par les modeles locaux
                      "BlockNotes"):                     # noms d'applis deformes
            self.assertIn(regle, self.p, f"regle perdue : {regle}")

    def test_relance_en_anglais_et_sans_phrase_perimee(self):
        """L'ancienne relance disait que les resultats d'outils etaient encore en
        francais : faux depuis la traduction, et une invitation au francais."""
        self.assertIn("ALWAYS answer in ENGLISH", self.r)
        self.assertIn("FAILED", self.r)
        self.assertNotIn("francais", self.r.lower())

    def test_reste_court(self):
        """~3 650 caracteres = 924 tokens reels. Garde-fou contre le regonflement."""
        self.assertLess(len(self.p), 4500)


class TestOutilsAPhraseFinale(unittest.TestCase):
    """Scenario reel (nova.log, 25/10) : apres deezer_control (« Opened Bigflo &
    Oli on Deezer. »), la relance du modele a coute une requete (et un 429,
    7 s d'attente)... pour dire « playing your favorite tracks now », ce qui
    etait faux. Le resultat d'un tel outil EST la reponse."""

    def _appels(self, b):
        compte = {"n": 0}
        original = b._call_llm

        def _compte():
            compte["n"] += 1
            return original()

        b._call_llm = _compte
        return compte

    def test_pas_de_relance_apres_la_meteo(self):
        b = _script(_make_brain(), [_tool_call("get_weather", city="Lyon"),
                                    {"content": "Reformulation inutile."}])
        compte = self._appels(b)
        out = b.chat("quelle météo demain ?")
        self.assertEqual(compte["n"], 1, "un seul appel au modele")
        self.assertIn("get_weather ok", out)

    def test_relance_garde_le_chainage(self):
        """open_app est souvent suivi de type_text : la relance reste."""
        b = _script(_make_brain(), [_tool_call("open_app", name="notepad"),
                                    _tool_call("type_text", text="bonjour"),
                                    {"content": "C'est fait."}])
        compte = self._appels(b)
        b.chat("ouvre le bloc-notes et écris bonjour")
        self.assertEqual(compte["n"], 3)
        self.assertIn(("type_text", {"text": "bonjour"}), _EXECUTED)

    def test_un_echec_garde_la_relance(self):
        b = _script(_make_brain(), [_tool_call("deezer_control", query="zzz"),
                                    {"content": "Sorry, I couldn't find it."}])
        compte = self._appels(b)
        with mock.patch.object(_module_brain, "execute_tool",
                               return_value="FAILED: I found nothing on Deezer for 'zzz'."):
            out = b.chat("mets zzz")
        self.assertEqual(compte["n"], 2)
        self.assertEqual(out, "Sorry, I couldn't find it.")

    def test_desactivable(self):
        b = _script(_make_brain(conclure_outils_finaux=False),
                    [_tool_call("get_weather", city="Lyon"), {"content": "Reformulé."}])
        compte = self._appels(b)
        self.assertEqual(b.chat("météo ?"), "Reformulé.")
        self.assertEqual(compte["n"], 2)


class TestJeuFixe(unittest.TestCase):
    """Mode tool_selection: "fixe" (essai du cache de prompt Groq).

    Mesure : avec des outils choisis par phrase, 0 token en cache ; avec un
    debut de prompt identique, 93 % du prompt en cache une fois sur trois
    environ. Le jeu doit donc etre STRICTEMENT identique d'une demande a
    l'autre — sans jamais priver le modele d'un outil dont il a besoin."""

    NOMS = ["open_app", "get_weather", "set_timer", "read_file", "list_files", "wikipedia"]

    def _brain(self, proche, similarite=1.0):
        import numpy as np
        b = _make_brain()
        b._tool_selection, b._tool_topk = "fixe", 1
        b._outils_fixes = ["set_timer"]
        b._embed_pret = threading.Event()
        b._embed_pret.set()
        schemas = [{"type": "function", "function": {"name": n, "description": n,
                                                    "parameters": {"type": "object"}}}
                   for n in self.NOMS]
        b._emb_schemas = schemas
        b._tool_vecs = np.eye(len(schemas), dtype="float32")
        noms = self.NOMS

        class _Modele:
            def encode(self, textes, normalize_embeddings=True):
                v = np.zeros((1, len(noms)), dtype="float32")
                v[0, noms.index(proche[textes[0]])] = similarite
                return v

        b._embed_model = _Modele()
        return b, schemas

    def _noms(self, outils):
        return [s["function"]["name"] for s in outils]

    def test_meme_jeu_pour_deux_demandes_differentes(self):
        proche = {"quelle météo demain ?": "get_weather", "mets un minuteur": "set_timer"}
        b, schemas = self._brain(proche)
        with mock.patch.object(_module_brain, "TOOL_SCHEMAS", schemas), \
                mock.patch.object(_module_brain, "CORE_TOOLS", {"open_app", "get_weather"}):
            a = self._noms(b._select_tools("quelle météo demain ?"))
            c = self._noms(b._select_tools("mets un minuteur"))
        self.assertEqual(a, c, "le debut du prompt doit etre identique")
        self.assertEqual(a, ["open_app", "get_weather", "set_timer"])

    def test_echappatoire_si_l_outil_manque(self):
        """« lis le fichier » : read_file n'est pas dans le jeu fixe."""
        b, schemas = self._brain({"lis le fichier": "read_file"})
        with mock.patch.object(_module_brain, "TOOL_SCHEMAS", schemas), \
                mock.patch.object(_module_brain, "CORE_TOOLS", {"open_app", "get_weather"}):
            noms = self._noms(b._select_tools("lis le fichier"))
        self.assertIn("read_file", noms)

    def test_bavardage_garde_le_jeu_fixe(self):
        """« Merci. » a toujours un outil « le plus proche » (list_todos, a 0,49
        sur les phrases reelles) : ce n'est pas un besoin, le cache doit rester."""
        b, schemas = self._brain({"Merci.": "read_file"}, similarite=0.49)
        with mock.patch.object(_module_brain, "TOOL_SCHEMAS", schemas), \
                mock.patch.object(_module_brain, "CORE_TOOLS", {"open_app", "get_weather"}):
            noms = self._noms(b._select_tools("Merci."))
        self.assertEqual(noms, ["open_app", "get_weather", "set_timer"])

    def test_sans_embeddings_jeu_fixe(self):
        b, schemas = self._brain({})
        b._embed_model = None
        with mock.patch.object(_module_brain, "TOOL_SCHEMAS", schemas), \
                mock.patch.object(_module_brain, "CORE_TOOLS", {"open_app"}):
            self.assertEqual(self._noms(b._select_tools("n'importe quoi")),
                             ["open_app", "set_timer"])


class TestAttendreGroq(unittest.TestCase):
    """Scenario reel (nova.log, 18:46:22) : quota Groq atteint, « reessai
    conseille dans 14s ». Nova a bascule sur Ollama, qui a mis 31 s (45 s puis
    abandon la fois d'avant). Attendre 14 s Groq etait plus rapide, et meilleur."""

    def _brain(self, delai, max_attente=20, ollama=True):
        b = _make_brain()
        b._mode, b._use_groq, b._use_ollama = "fallback", True, True
        b._ollama_ok = ollama
        b._groq_max_wait_s = max_attente
        appels = []

        def _groq(on_delta=None):
            appels.append("groq")
            if appels.count("groq") == 1:          # 1er appel : 429
                b._groq_rate_limited = True
                b._groq_rate_limited_at = time.time()
                b._groq_retry_after = delai
                return None
            return {"content": "Groq."}

        def _ollama(on_delta=None):
            appels.append("ollama")
            return {"content": "Ollama."}

        b._call_groq_stream = _groq
        b._call_ollama_stream = _ollama
        b._call_groq = _groq
        b._call_ollama = _ollama
        return b, appels

    def test_attend_groq_si_le_delai_est_court(self):
        from unittest import mock
        b, appels = self._brain(delai=14)
        with mock.patch.object(_module_brain.time, "sleep") as dort:
            msg = b._call_llm_stream(lambda p: None)
        self.assertEqual(msg["content"], "Groq.")
        self.assertEqual(appels, ["groq", "groq"], "Ollama ne doit pas etre appele")
        self.assertAlmostEqual(dort.call_args[0][0], 14, delta=1)

    def test_bascule_si_le_delai_est_long(self):
        """45 s d'attente : mieux vaut Ollama que le silence."""
        from unittest import mock
        b, appels = self._brain(delai=45)
        with mock.patch.object(_module_brain.time, "sleep") as dort:
            msg = b._call_llm_stream(lambda p: None)
        self.assertEqual(appels, ["groq", "ollama"])
        self.assertEqual(msg["content"], "Ollama.")
        dort.assert_not_called()

    def test_quota_du_tour_precedent_pas_encore_leve(self):
        """Le 429 date du tour d'avant : on n'attend que le RESTE du delai."""
        from unittest import mock
        b, appels = self._brain(delai=14)
        b._groq_rate_limited, b._groq_retry_after = True, 14
        b._groq_rate_limited_at = time.time() - 5            # 9 s restantes
        appels.append("groq")                                 # le 429 a deja eu lieu
        with mock.patch.object(_module_brain.time, "sleep") as dort:
            msg = b._call_llm_stream(lambda p: None)
        self.assertEqual(msg["content"], "Groq.")
        self.assertNotIn("ollama", appels)
        self.assertAlmostEqual(dort.call_args[0][0], 9, delta=1)

    def test_appel_simple_aussi(self):
        from unittest import mock
        b, appels = self._brain(delai=14)
        with mock.patch.object(_module_brain.time, "sleep"):
            self.assertEqual(b._call_llm()["content"], "Groq.")
        self.assertNotIn("ollama", appels)

    def test_zero_garde_l_ancien_comportement(self):
        from unittest import mock
        b, appels = self._brain(delai=14, max_attente=0)
        with mock.patch.object(_module_brain.time, "sleep") as dort:
            b._call_llm_stream(lambda p: None)
        self.assertEqual(appels, ["groq", "ollama"])
        dort.assert_not_called()


class TestCompteReelDesTokens(unittest.TestCase):
    """Scenario reel : Nova journalisait « Requete ~5228 tokens », Groq en
    comptait 3 838 pour la meme requete. Regler le quota (tool_topk, prompt)
    sur un chiffre faux de 36 % menait a de mauvaises decisions, et le cache de
    prompt de Groq (tokens rembourses sur la limite par minute) restait
    invisible."""

    USAGE = {"prompt_tokens": 3838, "completion_tokens": 40,
             "prompt_tokens_details": {"cached_tokens": 3584}}

    def _brain(self):
        b = _make_brain()
        b._groq_model, b._groq_reasoning_effort = "openai/gpt-oss-120b", "low"
        b._build_messages = lambda: [{"role": "user", "content": "x"}]
        b._current_tools = lambda: []
        b._log_taille_requete = lambda m, o: None
        return b

    def test_streaming_journalise_le_compte_reel(self):
        from unittest import mock
        b = self._brain()
        flux = _FluxGroq([{"choices": [{"delta": {"content": "Hi."}}]},
                          {"choices": [{"delta": {}, "finish_reason": "stop"}],
                           "x_groq": {"usage": self.USAGE}}])
        with mock.patch.object(_module_brain.requests, "post", return_value=flux), \
                self.assertLogs("core.brain", level="INFO") as journal:
            b._call_groq_stream(lambda piece: None)
        self.assertTrue(any("3838 tokens envoyes (3584 en cache), 40 generes" in l
                            for l in journal.output), journal.output)

    def test_appel_simple_journalise_le_compte_reel(self):
        from unittest import mock

        class _Rep:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": "Hi."}, "finish_reason": "stop"}],
                        "usage": TestCompteReelDesTokens.USAGE}

        b = self._brain()
        with mock.patch.object(_module_brain.requests, "post", return_value=_Rep()), \
                self.assertLogs("core.brain", level="INFO") as journal:
            b._call_groq()
        self.assertTrue(any("3838 tokens envoyes (3584 en cache)" in l for l in journal.output),
                        journal.output)

    def test_estimation_proche_du_reel(self):
        """La requete mesuree : ~18 800 caracteres de JSON, 3 838 tokens reels."""
        import json
        b = _make_brain()
        vide = len(json.dumps([{"role": "user", "content": ""}], ensure_ascii=False)) + len("[]")
        messages = [{"role": "user", "content": "x" * (18821 - vide)}]
        with self.assertLogs("core.brain", level="INFO") as journal:
            b._log_taille_requete(messages, [])
        estime = int(journal.output[0].split("~")[1].split()[0])
        self.assertLess(abs(estime - 3838) / 3838, 0.10, f"estimation {estime} pour 3838 reels")


class TestReponseVide(unittest.TestCase):
    """Scenario reel (nova.log, 18:13:44) : « température de demain ? », Groq
    repond en 1,6 s... un texte VIDE, sans appel d'outil. Nova est restee
    muette, et le journal n'en disait pas la cause. gpt-oss raisonne avant de
    repondre, et ses tokens de reflexion sont pris sur max_tokens."""

    def test_jamais_de_silence(self):
        b = _script(_make_brain(), [{"content": ""}])
        self.assertTrue(b.chat("quelle température demain ?").strip(),
                        "réponse vide : Nova reste muette")

    def test_apres_une_action_dit_ce_qui_a_ete_fait(self):
        b = _script(_make_brain(), [_tool_call("open_app", name="chrome"), {"content": ""}])
        self.assertIn("open_app ok", b.chat("ouvre chrome"))

    def test_effort_de_raisonnement_seulement_pour_gpt_oss(self):
        """Les modeles Llama ne connaissent pas reasoning_effort."""
        b = _make_brain()
        b._groq_reasoning_effort = "low"
        b._groq_model = "openai/gpt-oss-120b"
        self.assertEqual(b._groq_options_raisonnement(), {"reasoning_effort": "low"})
        b._groq_model = "llama-3.3-70b-versatile"
        self.assertEqual(b._groq_options_raisonnement(), {})

    def test_le_streaming_envoie_l_effort_et_trace_la_cause(self):
        from unittest import mock
        b = _make_brain()
        b._groq_model, b._groq_reasoning_effort = "openai/gpt-oss-120b", "low"
        b._build_messages = lambda: [{"role": "user", "content": "x"}]
        b._current_tools = lambda: []
        b._log_taille_requete = lambda m, o: None
        envoye = {}

        def _post(url, json=None, **k):
            envoye.update(json)
            return _FluxGroq([{"choices": [{"delta": {"role": "assistant"}}]},
                              {"choices": [{"delta": {}, "finish_reason": "length"}]}])

        with mock.patch.object(_module_brain.requests, "post", side_effect=_post), \
                self.assertLogs("core.brain", level="INFO") as journal:
            message = b._call_groq_stream(lambda piece: None)
        self.assertEqual(envoye.get("reasoning_effort"), "low")
        self.assertEqual(message["content"], "")
        self.assertTrue(any("finish_reason=length" in l for l in journal.output),
                        journal.output)


class TestDisponibiliteModeles(unittest.TestCase):
    def test_groq_respecte_le_delai_annonce(self):
        """Groq annonce « retry in 19s » : inutile d'attendre 60 s."""
        import time
        b = _make_brain()
        b._groq_rate_limited = True
        b._groq_retry_after = 19
        b._groq_rate_limited_at = time.time() - 25
        self.assertTrue(b._groq_ready())
        b._groq_rate_limited_at = time.time() - 5
        self.assertFalse(b._groq_ready())

    def test_delai_par_defaut_si_non_annonce(self):
        import time
        b = _make_brain()
        b._groq_retry_after = 0
        b._groq_rate_limited_at = time.time() - 30
        self.assertFalse(b._groq_ready())
        b._groq_rate_limited_at = time.time() - 61
        self.assertTrue(b._groq_ready())

    def test_ollama_mis_de_cote_apres_timeout(self):
        """Sans ca, chaque demande suivante repayait 45 s d'attente."""
        b = _make_brain()
        b._ollama_ok = True
        b._ollama_slow_until = 0.0
        self.assertTrue(b._ollama_usable())
        b._note_ollama_slow()
        self.assertFalse(b._ollama_usable())


class TestPromptRelance(unittest.TestCase):
    def test_relance_utilise_le_prompt_court(self):
        b = _make_brain()
        b._system_prompt = "PROMPT COMPLET " * 50
        b._system_prompt_court = "PROMPT COURT"
        b._tools_core_only = True
        self.assertEqual(b._build_messages()[0]["content"], "PROMPT COURT")
        b._tools_core_only = False
        self.assertIn("PROMPT COMPLET", b._build_messages()[0]["content"])


class TestPasDePollution(unittest.TestCase):
    """La doublure du registre ne doit pas survivre a ce fichier."""

    def test_la_doublure_ne_reste_pas_dans_sys_modules(self):
        """Scenario reel : la doublure restait dans sys.modules, test_registry
        (importe apres, ordre alphabetique) recevait un registre a 5 outils, et
        ses 5 tests se sautaient en accusant une dependance manquante. Retirer
        le sys.modules.pop() en haut de ce fichier fait echouer ce test."""
        mod = sys.modules.get("core.tools.registry")
        if mod is None:
            return          # ce fichier lance seul : la doublure a bien ete retiree
        # Un autre module de test a reimporte le VRAI registre : ce doit etre lui.
        self.assertIsNot(
            getattr(mod, "execute_tool", None), _fake_execute_tool,
            "la doublure du registre a survecu a test_brain_chaining")


# EN FIN DE FICHIER, et nulle part ailleurs : Python execute de haut en bas, donc
# un unittest.main() place au milieu ne voit que les classes deja definies. Il
# etait ici apres TestTroncatureHistorique : `python tests/test_brain_chaining.py`
# annoncait « Ran 11 tests ... OK » en ignorant silencieusement les 7 classes
# suivantes. Un faux vert, sur le fichier qu'on lance justement seul pour
# verifier un correctif.
if __name__ == "__main__":
    unittest.main()
