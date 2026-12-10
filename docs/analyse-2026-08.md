# NOVA — Analyse d'avancement & pistes d'évolution

*Revue du code réel `C:\Dev\agent` — 17 août 2026*
*(Remplace l'analyse précédente, faite à tort sur les copies du 14 août stockées dans le projet Claude. Celles-ci ont ~3 jours de retard sur ton dépôt et m'ont fait signaler comme « à faire » des choses déjà livrées. Désolé.)*

---

## 1. Ce qui a été construit

**81 outils chargés, 47 tests unitaires, 12 modules `core/`, 9 plugins.** Voilà l'état réel.

Depuis la version que j'avais lue, tu as livré — entre autres — les points suivants :

| Livré | Où |
|---|---|
| **Système de plugins** : un fichier dans `plugins/` = un outil, zéro modification du registre | `plugin_api.py`, `plugin_loader.py`, `registry.py` (600 → 62 lignes) |
| **Sélection sémantique d'outils** par embeddings, avec repli mots-clés puis `all` | `brain.py:_select_tools`, `_TOOL_HINTS` |
| **Streaming LLM → TTS pipeliné** : la voix démarre à la 1re phrase pendant que le modèle génère | `speaker.speak_stream_*`, `agent._respond_streaming_pipeline` |
| **Cache TTS** des phrases courtes récurrentes (latence quasi nulle sur les confirmations) | `speaker._cache_put` |
| **STT à deux vitesses** : `small` + `beam=1` en veille, `large-v3` + `beam=5` + biais de vocabulaire en conversation | `transcriber.py` |
| **Barge-in** avec empreinte vocale optionnelle (resemblyzer) | `listener.wait_for_speech`, `voiceprint.py`, `enroll_voice.py` |
| **Mute propre** : le callback jette les chunks à la source, purge à la reprise | `listener.set_muted` |
| **Micro résolu par NOM + WASAPI**, rééchantillonnage anti-repliement, repli multi-combinaisons | `listener._resolve_device`, `_open_one` |
| **Index de fichiers en cache** (TTL 5 min, élagage `node_modules`/`venv`/`.git`) + recherche floue | `files_tool._build_index` |
| **Mémoire long terme** persistée, injectée dans le prompt système au démarrage | `memory_tool.py`, `brain.__init__` |
| **Résumé automatique** de l'historique long au lieu d'une troncature | `brain._compress_history_if_needed` |
| **Routeur d'intentions local** : heure, volume, média, batterie, todo sans appel LLM | `intent_router.py` |
| **Conscience du contexte** : fenêtre active injectée en note système | `context.py` |
| **Proactivité** : rappels d'agenda par notification Windows | `agent._proactivity_loop` |
| **OCR local** `read_screen_text` + capture limitée à la **fenêtre active** | `screen.py` |
| **Clé Groq en variable d'environnement**, priorité sur le fichier | `brain.py:182` |
| **Logging rotatif** vers `nova.log` (indispensable en `pythonw`) | `logging_setup.py` |
| **Panneau de réglages** UI + persistance des overrides, bouton mute | `agent.get_settings/save_settings` |
| **47 tests unitaires** avec skip automatique des dépendances lourdes | `tests/` |

Les 81 outils couvrent : système/fenêtres, fichiers (recherche contenu, conversion, rangement, zip, OCR), web (Wikipédia, traduction, définitions, conversions, actu, bourse, résumé d'URL, itinéraires), communication (mail SMTP/IMAP, agenda, Discord), média (Deezer, YouTube, volume par app, sortie audio), personnel (briefing quotidien, préférences, contacts, chrono).

**Le niveau est nettement au-dessus de ce que j'avais décrit.** Ce n'est plus « LLM + outils » : il y a de la mémoire persistante, du contexte, de la proactivité et une architecture extensible.

---

## 2. Le blocage principal restant

### `brain.py:384-393` — Nova efface la trace de ses propres actions

```python
if direct_answer:
    n_to_remove = len(normalized_calls) + 1
    del self._history[-n_to_remove:]          # ← la séquence outil disparaît
    self._history.append({"role": "assistant", "content": direct_answer})
    return direct_answer                       # ← et on sort de la boucle
```

Deux effets, tous les deux visibles à l'usage :

**a) Le chaînage séquentiel d'actions est impossible.** Ton prompt système dit pourtant :

> « PLANIFICATION : Si une demande nécessite plusieurs actions, DÉCOMPOSE-la et appelle les outils nécessaires les uns après les autres (ex: ouvrir une app puis taper du texte). »

Mais dès qu'un outil d'action retourne, `direct_answer` est posé et `chat()` sort de la boucle `for _ in range(self._max_iter)`. « Ouvre le bloc-notes **et** écris bonjour » ne peut fonctionner que si le modèle émet les deux `tool_calls` dans **le même message** — donc sans que l'étape 2 puisse dépendre du résultat de l'étape 1. Le `max_tool_iterations: 5` de ta config n'est en pratique atteignable que via les outils de lecture exemptés (`web_search`, `answer_from_web`, `search_files`, `summarize_document`, `read_screen_text`, `summarize_url`, `ocr_file`).

**b) Aucune mémoire des actions.** « Rouvre le fichier de tout à l'heure », « refais ça », « et ferme-le maintenant » : l'historique ne contient que la phrase de confirmation, jamais quel fichier ni quel outil.

**Le commentaire explique bien la cause** (Ollama renvoie HTTP 400 s'il voit des `tool_calls` dans le contexte au tour suivant). Mais le correctif est ailleurs : **un adaptateur de sérialisation par backend.**

Garde un historique canonique complet en interne. Au moment de construire la requête :
- **Groq** → format OpenAI standard, `tool_calls` + messages `tool` tels quels.
- **Ollama** → aplatis chaque séquence outil en texte digestible, par exemple un message `assistant` : `« [action] open_file(TD3.pdf) → J'ai ouvert TD3.pdf »`.

Ollama ne voit jamais de `tool_calls` dans l'historique, donc plus de 400 — et Nova garde la mémoire complète de ce qu'elle a fait. C'est ~40 lignes dans `_build_messages`, et ça débloque à la fois la planification et la continuité conversationnelle.

### Effet de bord voisin : le routeur d'intentions crée un trou

`agent.py:484-495` — quand `intent_router.route()` répond, on `return` sans rien écrire dans `brain._history`. L'échange n'existe pas pour le cerveau. Conséquence : « quelle heure ? » puis « et dans 3 heures ? » → Nova n'a aucun contexte.

**Fix (3 lignes) :** injecter la paire dans l'historique du brain avant de sortir.

```python
self.brain.note_exchange(text, quick)   # append user + assistant, sans appel LLM
```

---

## 3. Frictions confirmées, par ordre de coût/bénéfice

| # | Constat | Où | Effort |
|---|---|---|---|
| 1 | **`escape` capté globalement** sur tout le PC tant que Nova tourne — jeux, Blender, dialogues, VS Code. Avec `start_hidden: true`, c'est permanent. | `agent.py:792` | 15 min |
| 2 | **`open_file` : `subprocess.Popen(["start","",path], shell=True)`** — la liste est re-jointe par le shell ; un chemin avec `&` ou `"` casse. `os.startfile(path)` fait la même chose, sans shell. | `files_tool.py:219` | 2 min |
| 3 | **Modèle vision mort en valeur par défaut.** Le code retombe sur `meta-llama/llama-4-scout-17b-16e-instruct` — que tu as toi-même documenté comme supprimé (404) — si la clé de config manque. | `brain.py:208`, `screen.py:192` | 5 min |
| 4 | **`wake.enabled` ne fait toujours rien** : lu ligne 66, jamais testé ensuite. Mettre `false` ne désactive pas l'écoute passive. | `agent.py:66` | 10 min |
| 5 | **`fast_intents` absent de `config.yaml`** alors que le code le lit (défaut `True`). Un réglage actif mais invisible. | `agent.py:484` | 2 min |
| 6 | **README daté du 30 mai.** Il décrit Alt+J comme « réveiller/endormir » (c'est afficher/masquer), dit de mettre la clé Groq dans `config.yaml` (c'est une variable d'env), liste 7 capacités sur 81, et ne mentionne ni wake word, ni plugins, ni barge-in, ni mute, ni réglages, ni tests. C'est le seul document d'entrée du projet. | `README.md` | 1 h |
| 7 | **Barge-in et pipeline TTS sont mutuellement exclusifs** (`agent.py:505 : and not self._barge_in`). Activer l'interruption vocale fait perdre la basse latence. Ce n'est pas une fatalité : le lecteur de flux a déjà `interrupt()`, il « suffit » de brancher le moniteur barge-in sur `_respond_streaming_pipeline`. | `agent.py:505` | ~2 h |
| 8 | **`_clean_for_display` / `_clean_for_speech`** : ~150 lignes de regex LaTeX toujours dupliquées entre `agent.py` et `speaker.py`. Une correction dans l'une ne suit pas dans l'autre. | à factoriser en `core/text_utils.py` | 1 h |
| 9 | **Réentrance `voice_confirm`** : appelé depuis `brain.chat` dans un `ThreadPoolExecutor(timeout=120)`. Si le timeout tombe pendant que la confirmation attend une réponse, le thread abandonné continue de consommer la Queue micro pendant que la boucle principale reprend. Deux consommateurs sur le même flux. Rare mais réel. | `agent.py:213`, `brain.py:332` | ~2 h |
| 10 | **Vecteurs d'outils recalculés à chaque démarrage** : `SentenceTransformer` + encodage de 81 descriptions à chaque boot. `np.save` du cache (invalidé par un hash des schémas) rendrait le démarrage sensiblement plus court. | `brain._init_embeddings` | 30 min |
| 11 | `silero_vad.onnx` dupliqué (racine + `core/`, 2,3 Mo chacun) ; dossier `Jarvis/` vide. | — | 2 min |

---

## 4. Outils : ce qui manque vraiment maintenant

Avec 81 outils, la question n'est plus « lesquels ajouter » mais **lesquels sont réellement utilisables**.

### 4.1 `click` reste inutilisable — c'est le plus gros trou fonctionnel

```
'description': 'Clique a des coordonnees ecran precises en pixels'
```

Le LLM doit fournir x/y, mais **rien dans le système ne les lui donne**. `analyze_screen` renvoie du texte libre (et son prompt force « 2-3 phrases, à l'oral ») ; `read_screen_text` renvoie du texte OCR sans positions. Le modèle ne peut que deviner. En pratique, `click` clique au hasard ou n'est jamais appelé.

**`click_element(description)`** — la brique qui manque :

1. **Arbre d'accessibilité Windows** (`uiautomation` ou `pywinauto`) : énumère les contrôles cliquables de la fenêtre active avec leur nom et leur rectangle. Fiable, instantané, aucun LLM. Couvre la majorité des applis natives et Win32.
2. **Repli OCR positionné** : tu as déjà pytesseract ; `image_to_data` donne les bounding boxes que `image_to_string` jette. Le centre de la boîte du texte demandé = les coordonnées du clic.
3. **Repli vision** en dernier recours seulement.

C'est ce qui fait passer le contrôle PC de « démo » à « ça marche », et ça réutilise des dépendances déjà installées.

### 4.2 Contrôle du navigateur

`open_url` / `web_search` / `answer_from_web` couvrent bien la lecture. Ce qui manque : **agir dans une page**. Playwright ou CDP branché sur le Chrome/Opera **déjà ouvert** (port de débogage) permettrait « remplie ce formulaire », « extrais ce tableau », « clique sur le 3e résultat » — impossible aujourd'hui autrement qu'à l'aveugle.

### 4.3 `run_python(code)` sandboxé

Un seul outil qui multiplie les capacités : calculs, conversions arbitraires, manipulation de données, génération de graphiques. À isoler strictement (sous-processus dédié, timeout dur, pas de réseau, dossier temporaire jetable, `destructive=True`).

### 4.4 Compléments à faible coût

- **`google_calendar` / CalDAV** — ton agenda est local (`nova_agenda.json`). La proactivité ne vaut que ce que vaut la source d'événements ; branchée sur ton vrai agenda, elle devient utile tous les jours.
- **`focus_mode`** — couper notifications + Discord + mettre en plein écran, en un mot. Usage étudiant direct.
- **`git_status` / `run_command`** sur `C:\Dev` — tu codes, Nova peut suivre tes dépôts.
- **Home Assistant / MQTT** — tu as déjà l'écosystème Raspberry Pi.
- **`type_text` mérite un garde-fou** : il n'est pas marqué destructif et écrit dans la fenêtre active, quelle qu'elle soit. Une hallucination de `open_app` + `type_text` peut taper n'importe où. Au minimum : vérifier que la fenêtre active est bien celle attendue, ou passer en `destructive=True` au-delà de N caractères.

---

## 5. Architecture : ce qui reste vers l'autonomie

### 5.1 Auto-extension — c'est maintenant à portée

Le système de plugins était le prérequis, et il est fait. Le chemin est direct :

1. Nova échoue → elle détecte qu'aucun outil ne couvre la demande.
2. Elle écrit un fichier dans `plugins/generated/` au format `Tool` + `make_schema` (le format est simple et `fun.py` sert déjà de modèle).
3. Elle génère un test dans `tests/` et l'exécute en sous-processus.
4. Test vert → elle te résume l'outil **à voix haute** et demande validation.
5. Tu valides → `importlib` recharge, `registry._load_tools()` réenregistre, l'outil est disponible **sans redémarrer**.
6. Journalisation ; désactivation automatique après 3 échecs en usage réel.

Non négociable : validation humaine avant chargement, dossier `generated/` séparé pour tout révoquer d'un coup, et audit de tout code généré.

### 5.2 Proactivité générique

`_proactivity_loop` ne lit que `nova_agenda.json`. Le squelette est bon, il lui manque un **moteur de règles** sur l'état du monde que tu collectes déjà en partie (fenêtre active via `context.py`, batterie via `system_tool`, heure, apps ouvertes) :

| Condition | Réaction |
|---|---|
| batterie < 15 % et débranché | notification |
| événement agenda dans 15 min | déjà fait  |
| même app en focus > 2 h | rappel de pause (opt-in) |
| minuteur/alarme | déjà fait  |

Avec un **budget d'interruption** (max N/heure) et un silence automatique si un jeu ou une visio est au premier plan. C'est le point où ce type de projet devient insupportable s'il est mal calibré.

### 5.3 Mémoire — passer du texte plat au sémantique

`memory_tool` stocke une liste de chaînes, injectée **intégralement** dans le prompt système à chaque session. Ça marche très bien à 20 faits ; à 200, ça mange le contexte et dilue le signal.

Prochaine étape : embeddings (tu charges **déjà** `sentence-transformers` pour la sélection d'outils, donc coût marginal nul) → n'injecter que les N faits pertinents pour la requête en cours. Et une **mémoire épisodique** séparée (SQLite : quand, quoi, quel outil, quel résultat) pour « qu'est-ce que je faisais mardi soir ? ».

### 5.4 Mode planificateur

Une fois le §2 corrigé, pour les demandes lourdes (« prépare ma session de révision ») : Nova produit un plan explicite, **l'annonce**, attend un « vas-y », l'exécute étape par étape, et s'arrête pour demander en cas d'échec plutôt que d'improviser. L'annonce préalable est ce qui rend l'autonomie acceptable.

---

## 6. Latence — où sont les vraies secondes maintenant

Les gros leviers sont pris (STT à deux vitesses, streaming, pipeline TTS, cache de phrases, routeur local). D'après `nova.log`, Groq streaming répond en **0,8–1,4 s**. Ce qui reste :

**1. `silence_ms: 700`** est maintenant le plus gros contributeur fixe. Ton VAD Silero avec hystérésis (`threshold_release: 0.35`) est assez robuste pour tenter 500 ms — c'est 200 ms gagnées sur *chaque* tour, ressenti immédiatement.

**2. `large-v3` → `large-v3-turbo`** en conversation : ~4× plus rapide, qualité quasi identique sur du français propre avec ton `initial_prompt` de biais. Le modèle de veille `small` reste parfait où il est.

**3. Le wake word passe toujours par Whisper.** `small` + `beam=1` est déjà un gros progrès, mais tu transcris quand même chaque énoncé ambiant sur GPU en permanence. `openWakeWord` (CPU, ~1 % d'un cœur, modèle entraînable sur « Nova ») supprimerait cette charge et la plupart des faux positifs — ta liste de 25 variantes dans `config.yaml` montre bien que la détection par transcription reste fragile.

**4. Router de modèles.** `intent_router` couvre les cas triviaux en dur. Une seconde couche — `qwen2.5:3b` local pour les intentions à un seul outil, `gpt-oss-120b` pour le raisonnement — économiserait le quota Groq et couvrirait ce que les regex ne captent pas.

---

## 7. Ordre de bataille suggéré

**Cette semaine — les quick wins** *(quelques heures en tout)*

1. `escape` scopé à la parole (ou raccourci dédié)
2. `os.startfile` dans `open_file`
3. Modèle vision par défaut → celui de ta config
4. `wake.enabled` branché, `fast_intents` documenté dans le YAML
5. `silence_ms: 700 → 500`
6. README réécrit (c'est la porte d'entrée du projet)

**Semaine 2 — débloquer le chaînage** *(le vrai gain)*

7. Adaptateur de sérialisation par backend → supprimer le hack `direct_answer`
8. Injecter les réponses du routeur d'intentions dans l'historique du brain
9. Vérifier que « ouvre le bloc-notes et écris X » fonctionne enfin, et ajouter un test dessus

**Semaines 3-4 — utilisabilité**

10. `click_element` par UIA + OCR positionné
11. Factoriser `text_utils.py`
12. Cache disque des vecteurs d'outils
13. Barge-in compatible avec le pipeline TTS

**Mois 2 — capacités**

14. `run_python` sandboxé
15. Contrôle navigateur (Playwright/CDP)
16. Agenda réel (CalDAV/Google)
17. Mémoire sémantique + épisodique

**Mois 3 — autonomie**

18. Moteur de règles proactives + budget d'interruption
19. Mode planificateur avec annonce préalable
20. Auto-extension avec validation humaine

---

## En résumé

Le projet est bien plus avancé que ce que suggérait la copie de trois jours. La qualité du code est constante : les commentaires expliquent le *pourquoi* (l'ordre des DLL NVIDIA, l'anti-repliement du rééchantillonnage, le mute à la source), les replis sont partout, et 47 tests couvrent les parties risquées. C'est solide.

Il reste **un** obstacle structurel : `direct_answer` qui efface l'historique d'outils. Tant qu'il est là, Nova ne peut pas enchaîner deux actions dépendantes ni se souvenir de ce qu'elle vient de faire — donc pas planifier, donc pas être autonome. Tout le reste est de l'incrémental ; ça, c'est le verrou.

Après : `click_element` pour que le contrôle PC devienne fiable, puis l'auto-extension, que ton système de plugins rend maintenant vraiment accessible.
