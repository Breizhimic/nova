# NOVA — Analyse d'octobre : structure, quota, latence

*Revue du 25 octobre 2026, à côté de celle d'août (`analyse-2026-08.md`).*
*Chaque chiffre ci-dessous a été **mesuré** sur ta machine (RTX 4080 Laptop
12 Go, Groq gratuit), pas estimé. Les correctifs qui en découlent sont livrés,
avec leurs tests ; la section 6 dit ce qui reste.*

---

## 1. Où en est Nova

Depuis août, le verrou structurel (Nova effaçait la trace de ses actions) est
levé, et Nova a gagné : barge-in par empreinte vocale (Alkove), sortie en
anglais avec la voix `af_heart`, reprise après un plantage d'espeak-ng, et
**211 tests** — dont un filet qui garantit qu'aucun test n'exécute un vrai outil.

Le frein n'est plus fonctionnel. Il est **économique** — le quota Groq gratuit
— et **temporel** : démarrage, latence de la voix.

---

## 2. Structure — état des lieux

| Constat | Verdict |
|---|---|
| `core/`, plugins, tests, docs, schéma : l'organisation tient | rien à faire |
| `brain.py` (≈ 1 400 lignes) a **quatre** fonctions d'appel au modèle (Groq/Ollama × streaming ou non), avec la gestion d'erreurs dupliquée. Le correctif de la réponse vide a dû être posé deux fois | à factoriser au prochain correctif qui les touche, pas avant |
| Deux maisons pour les outils : `plugins/` (la règle) et l'ancien `_builtin_impl.py` (1 115 lignes, schémas verrouillés par un test) | migrer ne rapporte rien |
| Dix scripts à la racine mêlent l'application, les bancs (`essai_alkove.py` 944 lignes, `essai_voix.py` 523) et les utilitaires | cosmétique : un dossier `scripts/` obligerait à corriger les chemins dans le README et les docs |
| `voice_profile.npy` (ancienne empreinte resemblyzer) : plus rien ne le lit | à supprimer (ignoré par git) |
| Trois **cuDNN** dans le venv : torch 9.1, ctranslate2 9.10, nvidia 9.23 | invariant ajouté à `CLAUDE.md` |
| **L'ordre de chargement natif est fragile** (section 5) | invariant ajouté à `CLAUDE.md` |

---

## 3. Quota Groq — ce que disent les mesures

### Le compte réel

| | Estimation de Nova | Compte réel de Groq |
|---|---|---|
| 1er appel (prompt + 28 outils) | ~5 228 | **3 838** |
| prompt système | — | 1 683 (44 %) |
| un schéma d'outil | ~110 | **~76** |
| question avec outil (2 appels) | ~7 500 | **~5 800** |

L'estimation se trompait de 36 %. Avec 8 000 tokens/minute pour
`gpt-oss-120b`, on peut faire **une question avec outil par minute**. Deux
questions en 12 s ont produit le 429 du 25 octobre.

### Les modèles retirés

Groq a retiré `llama-3.1-8b-instant` (résumé de l'historique) et `qwen/qwen3.6-27b`
(vision). Nova recevait un 404 qui passait inaperçu. Remplacés par
`qwen/qwen3.8-27b`, vérifié en direct.

### Le cache de prompt

Mesuré sur le vrai prompt de Nova :

- les tokens servis par le cache sont **remboursés** sur la limite par minute.
  Une requête est passée alors qu'il ne restait que 407 tokens ;
- il faut un début de prompt **identique, outils compris**. Change un seul
  outil, et c'est 0 token en cache. Comme la sélection par phrase change les
  outils à chaque demande, Nova n'en profitait **jamais** ;
- même avec un début identique, le cache n'est servi qu'**environ une fois sur
  trois** (3 sur 9), selon le serveur Groq qui répond. Il fonctionne par blocs
  de 512 tokens : 3 584 = 7 × 512, soit 93 % du prompt ;
- la position du message « fenêtre active » ne change rien de mesurable.

---

## 4. Latence — ce que disent les mesures

### Démarrage : 39 s, dont 23 pour les embeddings

| Étape | Durée |
|---|---|
| `import sentence_transformers` (sklearn ~4 s, transformers ~5 s) | **17,1 s** |
| chargement du modèle, en ligne (35 requêtes HuggingFace) | 5,5 s |
| même chargement, depuis le disque | 2,4 s |

### Kokoro : CPU contre GPU

Banc d'essai sur 8 phrases réelles de Nova, chacune vue pour la première fois :

| | Médiane par phrase | Total des 8 | VRAM |
|---|---|---|---|
| CPU (avant) | 1,42 s | 12,5 s | — |
| GPU, cuDNN EXHAUSTIVE | 0,39 s | 3,3 s | +2,2 Go (processus seul) |
| GPU, HEURISTIC + arène sobre | **0,38 s** | **3,2 s** | +1,7 Go (processus seul), **+0,6 Go dans Nova** |

### Whisper et Ollama

Whisper transcrit en 0,6 à 1,0 s. Après le chargement d'Ollama en VRAM, il est
passé à 2,8 à 3,2 s. C'est une corrélation, pas une preuve, mais le budget
mémoire la rend plausible :

| Occupant de la VRAM (12 Go) | |
|---|---|
| Whisper large-v3 + small | ~4,0 Go |
| embeddings | ~0,55 Go |
| Kokoro GPU | ~0,6 Go |
| **Nova au total** | **~5,2 Go** |
| Ollama `qwen2.5:7b` (secours) | ~5 Go |

Windows et Chrome comptent en plus : le secours local frôle la saturation.

---

## 5. L'ordre de chargement natif

Hors de l'ordre d'`agent.py`, le processus meurt d'une violation d'accès,
sans exception Python. Vérifié avec onnxruntime CPU **et** GPU, donc le défaut
est antérieur au passage au GPU :

- torch est le premier à initialiser CUDA après `add_nvidia_dll_dirs()` ;
- `import onnxruntime` puis `sentence_transformers`, sans la chaîne d'import de
  `core.brain`.

Dans Nova, Kokoro (GPU) puis Whisper initialisent CUDA avant torch. Cet ordre
est vérifié dans les deux modes de Kokoro, choix d'outils compris. Un script
d'essai doit le reproduire.

---

## 6. Ce qui a été fait

| | Correctif | Effet mesuré | Commit |
|---|---|---|---|
| A1 | Journaliser le compte réel de Groq, dont les tokens en cache ; estimation recalée (4,9 caractères par token) | le journal donne le vrai chiffre ; l'estimation, recalée sur la requête mesurée, ne surestime plus de 36 % | `c725958` |
| A2 | Sur un 429 court (20 s max), attendre Groq au lieu de basculer sur Ollama | 14 s d'attente au lieu de 31 à 45 s d'Ollama | `fa32299` |
| B | Embeddings chargés en arrière-plan, depuis le disque | `Brain()` : ~23 s → **2,2 s** ; 0 requête réseau | `5bc67d8` |
| C1 | Kokoro sur GPU (`onnxruntime-gpu`), repli CPU sûr, échauffement au chargement | phrase : 1,42 s → **0,24 à 0,38 s** ; 1re réponse : 0,36 s | `a63434f` |
| A5 | Essai du cache : `tool_selection: "fixe"` | jeu fixe tenu sur **32 des 32** phrases réelles | `3cec6fa` |

Chaque correctif a son test, qui échoue sans lui (vérifié), ou une mutation
détectée quand il s'agit d'une nouveauté.

### Deuxième vague, le soir même

| | Correctif | Effet mesuré | Commit |
|---|---|---|---|
| — | Deezer : appli (`deezer://`) au lieu du navigateur, lecture **vérifiée** dans le lecteur de Windows, coups de cœur | « mets Bigflo et Oli » ouvrait une page sans rien jouer, et le modèle annonçait « playing » | `8afd42b` |
| A3 | Pas de relance après un outil à phrase finale (météo, heure, minuteur, musique…) | une requête de moins (~2 000 tokens, ~1 s) par question de ce type | `6a5707a` |
| A4 | Prompt système en anglais | 1 676 → **924 tokens** ; relance 268 → 194 ; 8 cas sur 9 corrects en direct | `0931f6f` |
| — | Erreurs Groq **dans le flux** lues ; appel rejeté pour un `null` rejoué | « Ouvre TD3.pdf » échouait 3 fois sur 3 (12 outils, température 0,3), avec l'ancien prompt aussi | `15b083a` |
| C3 | `silence_ms` 700 → **600** (pas 500) | 100 ms par tour ; ta pause entre deux phrases dure 544 ms, 500 la coupait | `97611c5` |
| C2 | Whisper `large-v3-turbo` | 0,56 → 0,30-0,38 s, erreurs 9,0 → 5,2 %, VRAM 3,9 → 2,1 Go | `9fa1a9a` |

Deux découvertes en route :

- **Le rejet dans le flux.** En streaming, Groq répond HTTP 200 puis envoie
  `data: {"error": …}` quand il rejette un appel d'outil. Nova l'ignorait, d'où
  une réponse vide. gpt-oss remplit les paramètres optionnels avec `null`
  (`folder` pour `search_files`), et Groq rejette. C'est sans doute la cause de
  la réponse muette du 25/10 à 18:13.
- **Une mesure faussée, refaite.** Avec les deux modèles Whisper dans le même
  processus, turbo paraissait plus lent (1,14 s). Mesuré seul, dans deux ordres,
  il est deux fois plus rapide. Un banc doit isoler chaque candidat.

La VRAM de Nova est passée de **5,2 à 3,8 Go** (Whisper turbo), ce qui laisse de
la place au secours Ollama.

Essai A5 : sur les 5 premiers appels de ta session du 25/10 au soir, 0 token en
cache. Lors d'une vérification ensuite, 1 792 tokens sur 1 869 (96 %). Le
cache reste aléatoire : à juger sur une journée, comme prévu.

---

## 7. L'essai A5 — comment le juger

Le mode `"fixe"` est actif dans `config.yaml`. Après une journée d'usage normal :

```powershell
# Requêtes Groq et part servie par le cache
Select-String "tokens envoyes" nova.log | Select-Object -Last 40
# Demandes sorties du jeu fixe (outil absent du jeu)
Select-String "hors du jeu fixe" nova.log
# Quotas atteints
Select-String "quota atteint" nova.log
```

- **On garde** si au moins une requête sur quatre a des tokens en cache, et
  que les 429 se raréfient.
- **On revient** à `tool_selection: "embedding"` si le cache reste à 0, ou si
  Nova a manqué un outil (une demande ratée sans ligne « hors du jeu fixe »).
- **On ajuste** `outils_fixes` si la même sortie du jeu fixe revient souvent :
  l'outil concerné mérite d'y entrer.

---

## 8. Pistes restantes, par ordre de valeur

*A3, A4, C2 et C3, en tête de cette liste au départ, sont faits (section 6).*

1. **Juger l'essai A5** sur une journée d'usage (section 7).
2. **Secours Ollama** : 31 à 45 s à froid. Avec A2, il sert moins souvent, et
   Whisper turbo lui a rendu 1,8 Go de VRAM. À remesurer avant de changer de
   modèle.
3. **Factoriser les quatre appels au modèle de `brain.py`** au prochain
   correctif qui les touche. Les corrections du jour (réponse vide, compte
   réel, erreur dans le flux, attente de Groq) ont toutes dû être posées deux
   fois.
4. **Whisper hors ligne au démarrage** : comme les embeddings (B), il
   interroge HuggingFace à chaque lancement (~1 s, et une dépendance au réseau).
5. Les pistes fonctionnelles d'août restent valables : `click_element`,
   navigateur, `run_python`, agenda réel, auto-extension.

---

## En résumé

Nova fonctionne. Le mur, c'est le quota gratuit. Les correctifs du jour le
rendent **lisible** (A1), en **perdent moins** quand il est atteint (A2) et en
**dépensent moins** : prompt 45 % plus court (A4), pas de relance quand l'outil
a déjà répondu (A3), et un essai de cache en cours (A5). Une question avec
outil coûtait ~5 800 tokens ; elle en coûte ~4 900, ou ~3 100 sans relance.

Côté temps, Nova est prête ~20 s plus tôt (B). Elle transcrit deux fois plus
vite et plus juste (C2), valide ta phrase 100 ms plus tôt (C3) et parle ~1 s
plus tôt à chaque réponse (C1).

Côté fiabilité, Deezer joue vraiment, « Ouvre TD3.pdf » remarche, et un outil
à phrase finale dit lui-même la vérité au lieu de laisser le modèle inventer.
