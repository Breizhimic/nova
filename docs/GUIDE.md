# Nova — assistant vocal local

Agent vocal qui écoute, répond et **agit sur ton PC** (Windows). Il tourne en
arrière-plan, se réveille au wake word, dispose de plus de 80 outils, et change
d'interface selon la demande.

---

## Démarrer

```powershell
.\venv\Scripts\activate
python agent.py
```

Au démarrage auto du PC, utilise `lancer_nova.vbs` (lance Nova sans console).

Les embeddings qui choisissent les outils se chargent **en arrière-plan** :
`import sentence_transformers` coûte ~17 s à lui seul, et le cerveau mettait
~23 s à démarrer ; il rend maintenant la main en ~2 s, et le modèle est lu
depuis le disque, sans réseau. Une question posée avant la fin du chargement
(~15 s) l'attend, 30 s au plus, puis se rabat sur les mots-clés.
Une icône apparaît dans la barre système : **cyan pâle = veille**,
**cyan vif = à l'écoute**. Avec `start_hidden: true`, la fenêtre reste cachée.

### Clés et identifiants

Aucun secret ne vit dans un fichier du projet. Tout passe par des variables
d'environnement — pense à **rouvrir le terminal** après un `setx`, qui n'affecte
pas la session en cours.

```powershell
setx GROQ_API_KEY "gsk_..."                       # cerveau (obligatoire)

setx NOVA_EMAIL_ADDRESS   "toi@laposte.net"       # boîte mail principale
setx NOVA_EMAIL_PASSWORD  "ton-mot-de-passe"
setx NOVA_EMAIL2_ADDRESS  "toi@gmail.com"         # seconde boîte (optionnel)
setx NOVA_EMAIL2_PASSWORD "mot-de-passe-application"

setx NOVA_DISCORD_WEBHOOK "https://..."           # send_message (optionnel)
```

**laposte.net** utilise ton mot de passe habituel (`imap.laposte.net`, 993, SSL).
**Gmail** exige un mot de passe d'application : active d'abord la validation en
deux étapes, puis va sur `myaccount.google.com/apppasswords`.

Vérifie avant de lancer Nova :

```powershell
python diag_mail.py
```

Lecture seule — teste les connexions, montre le classement de tes derniers mails
et vérifie qu'un dossier Corbeille est identifiable sur chaque serveur.

---

## Utilisation

### À la voix

| Tu dis | Nova |
|---|---|
| « Hey Nova » | se réveille et ouvre son interface |
| « au revoir », « à plus », « bonne nuit » | se rendort et se cache |
| « efface la mémoire », « oublie tout » | vide la conversation en cours |
| *n'importe quoi, pendant qu'elle parle* | **elle se tait et t'écoute** (barge-in) — ta phrase n'est pas perdue |

Le **barge-in** ne réagit qu'à **ta** voix, grâce à une empreinte vocale : il marche
sur haut-parleurs, Nova ne se coupe pas sur son propre écho. Il coupe ~0,5 à 2 s
après le début de ta phrase, et ce que tu as dit pendant ce temps est repris.
Il faut s'enrôler une fois, **sur le micro que Nova utilise**, Nova fermée :

```powershell
python enroll_voice.py                  # 20 s de lecture
```

Change de micro ? Réenrôle-toi : une empreinte faite sur un autre micro reconnaît
mal. Sans empreinte, le barge-in se **désactive** tout seul (ligne `[BARGE]` dans
`nova.log`) plutôt que de laisser Nova se couper sur sa voix. Au casque seulement,
`barge_in.casque: true` coupe sur n'importe quelle parole, sans empreinte.

### Au clavier (raccourcis globaux, configurables)

| Raccourci | Effet |
|---|---|
| `Alt+J` | affiche / masque la fenêtre (Nova continue de tourner) |
| `Ctrl+Alt+N` | réveille / endort Nova sans le wake word |
| `Ctrl+Alt+Espace` | coupe la parole de Nova en cours |

### À la souris

Clic gauche sur l'icône systray → affiche la fenêtre. Clic droit → menu.
Dans la fenêtre : bouton **mute** (coupe le micro sans endormir Nova) et
panneau de **réglages** (vitesse et voix TTS, mode LLM, micro).

---

## Ce qu'elle sait faire

**Applications et fenêtres** — ouvrir/fermer une app, mettre une fenêtre au
premier plan, réduire, agrandir, ancrer à gauche/droite, changer de bureau
virtuel, régler le volume par application, changer de sortie audio.
Les noms déformés par la transcription sont rattrapés (« BlockNotes » → bloc-notes).

**Fichiers** — chercher par nom (index en cache, tolérant aux fautes), ouvrir
(seulement si tu le demandes : « où est mon TD3 ? » répond sans l'ouvrir),
lire, créer, modifier, chercher *dans* le contenu, convertir, ranger,
compresser, OCR d'une image, résumer un PDF/Word.

**Mails** — compte rendu visuel avec tri en personnels / notifications /
publicités, sur une ou plusieurs boîtes fusionnées, et mise à la corbeille des
publicités après validation. Voir plus bas.

**Web** — répondre à une question en lisant vraiment la page, résumer une URL,
Wikipédia, traduction, définitions, conversions d'unités, actualités, cours de
bourse et crypto, itinéraires, YouTube, Deezer.

**Deezer** — « mets Picasso de Bigflo et Oli », « mets mes coups de cœur » :
Nova ouvre le titre dans l'**appli** Deezer (lien `deezer://`) et lance la
lecture. Elle **vérifie** dans le lecteur de Windows que c'est bien ce titre
qui joue, et sinon elle le dit. Avant, elle ouvrait la page dans le navigateur
sans rien jouer, et le modèle annonçait quand même « playing ». Les coups de
cœur demandent ton profil Deezer (public) dans `config.yaml > deezer > profil`.

**Écran** — décrire ce qui est affiché (modèle de vision), lire le texte à
l'écran par OCR local, capturer.

**Organisation** — notes nommées, liste de tâches, minuteurs et alarmes,
agenda local avec rappels automatiques, contacts, préférences, briefing du jour.

**Système** — état de la machine, batterie, luminosité, presse-papier et son
historique, verrouiller / veille / redémarrer / éteindre.

**Mémoire** — Nova retient durablement ce que tu lui dis (`remember`) et s'en
sert pour personnaliser ses réponses d'une session à l'autre. Elle garde aussi
la trace de ses propres actions dans l'échange : « rouvre le fichier de tout à
l'heure » fonctionne.

---

## Les panneaux — Nova change d'interface

La voix reste l'interface principale ; un **panneau** est l'écran qui
l'accompagne quand l'information mérite d'être vue plutôt qu'entendue.

Le compte rendu des mails en est le premier usage : demande « fais le point sur
mes mails » et Nova affiche la liste classée, avec les compteurs par catégorie
et le détail des messages personnels — puis elle *commente* à l'oral au lieu de
réciter la liste.

### Le tri des publicités

La détection repose d'abord sur l'en-tête `List-Unsubscribe`, marqueur normalisé
de l'envoi de masse : gratuit, instantané, aucun appel au modèle.

Garde-fous, dans l'ordre :

1. une **notification de service** (GitHub, alerte de connexion, mention) n'est
   jamais une publicité, même avec un lien de désabonnement ;
2. un mail **transactionnel** (facture, code de vérification, colis, convocation,
   échéance) n'est jamais proposé à la suppression ;
3. le vocabulaire transactionnel a deux niveaux — « ta commande te manque ?
   -10 € » ne se fait pas passer pour une facture ;
4. sans en-tête propre, il faut **deux indices concordants**.

Rien n'est effacé : le mail est copié vers la Corbeille puis retiré de la boîte
de réception. Il reste récupérable. Nova identifie le vrai nom du dossier via
l'attribut IMAP `\Trash` plutôt qu'en devinant entre « Trash » et « Corbeille ».

Tu peux décocher une ligne à la souris puis dire « vas-y » : la sélection
affichée fait foi, et si tout est décoché, rien ne part. Le bouton et la voix
appellent le même outil.

**Nova ne rédige ni n'envoie jamais de réponse.** C'est une limite volontaire.

### Ajouter une vue

Un genre de panneau = un gabarit JS dans `ui/index.html` :

```js
const GABARITS = { mail_briefing: gabaritMailBriefing };
```

Côté Python, n'importe quel outil peut l'ouvrir :

```python
from core.ui_bridge import bridge as ui
ui.show_panel("mon_genre", {"titre": "...", "donnees": [...]})
```

Rien d'autre à modifier — ni le pont, ni le registre.

---

## Configuration — `config.yaml`

Le fichier est commenté en détail. Les réglages qu'on touche le plus :

| Clé | Rôle |
|---|---|
| `agent_name` | nom et wake word |
| `wake.enabled` | `false` → plus d'écoute passive, réveil au raccourci seul |
| `wake.variants` | orthographes que Whisper produit pour le nom (à enrichir) |
| `mic.name` | sous-chaîne du nom du micro (plus stable qu'un index) |
| `stt.model` / `stt.wake_model` | modèle de conversation (`large-v3-turbo` : 2× plus rapide et plus juste que `large-v3` sur ta voix, moitié moins de VRAM) / de veille (`small`) |
| `stt.initial_prompt` | mots à privilégier (noms d'apps, prénom, dossiers) |
| `vad.silence_ms` | silence avant de valider la fin de ta phrase (600 ; plus bas, ta pause de 544 ms entre deux phrases te coupe) |
| `tts.voice`, `tts.pipeline` | voix Kokoro, démarrage anticipé de la parole |
| `tts.pronunciation` | corrections de prononciation, mot par mot |
| `tts.device` | Kokoro sur GPU (`auto`) ou CPU (`cpu`) |
| `llm.mode` | `groq` / `ollama` / `fallback` |
| `llm.groq_reasoning_effort` | réflexion de gpt-oss avant de répondre — `low` par défaut |
| `llm.groq_max_wait_s` | quota Groq atteint : attente max avant de basculer sur Ollama (20 s) |
| `llm.chain_actions` | enchaînement des actions en plusieurs étapes |
| `llm.max_llm_calls_per_turn` | budget d'appels au modèle par demande |
| `llm.tool_topk` | nombre d'outils envoyés au modèle — **pèse sur le quota** |
| `llm.ollama_timeout` | délai avant d'abandonner le secours local |
| `llm.confirm_destructive` | confirmation vocale des actions sensibles |
| `barge_in.enabled` / `profile` / `casque` | couper Nova à la voix — empreinte vocale, ou VAD seul au casque |
| `files.read_write` / `read_only` | périmètre d'accès aux fichiers |

Les réglages modifiés depuis l'interface vont dans `config_local.yaml`, fusionné
par-dessus `config.yaml` — tes commentaires ne sont jamais écrasés.

### Enchaînement et quota

`chain_actions: true` (défaut) — après avoir exécuté des outils, Nova refait un
tour LLM : elle **voit** le résultat, peut enchaîner l'étape suivante (« ouvre le
bloc-notes **puis** écris X ») et se souvient de ce qu'elle a fait. Coût : ~1 s
de plus avant la confirmation **vocale** — l'action, elle, a déjà eu lieu.

`conclure_outils_finaux: true` — après un outil dont le résultat **est** la
réponse (météo, minuteur, volume, musique), Nova le dit sans rappeler le
modèle : une requête de moins (~2 000 tokens, ~1 s). C'est aussi plus honnête :
le 25/10, la relance avait annoncé « playing now » sur un Deezer qui ne jouait
rien. Un outil qui échoue (`FAILED`) garde la relance, pour que le modèle s'adapte.
Une phrase qui demande **deux choses** aussi (« la météo à Lyon **et** à
Villeurbanne », « mets un minuteur, ouvre le bloc-notes ») : le modèle n'appelle
qu'un outil par message, conclure après le premier perdrait la suite. Cette
relance-là repropose tous les outils du premier appel, et pas seulement le noyau.

`max_llm_calls_per_turn: 2` — un appel par étape réelle. Le tour qui ne servirait
qu'à dire « c'est fait », Nova le compose elle-même à partir des résultats, sans
dépenser de quota. Si le modèle devient injoignable après avoir agi, elle dit ce
qu'elle a fait plutôt qu'une erreur.

**Le palier gratuit Groq plafonne à 8 000 tokens/minute** pour
`openai/gpt-oss-120b`, et 200 000 par jour. Une question qui appelle un outil
coûte deux requêtes, ~4 900 tokens réels (~5 800 avant le prompt anglais), ou une
seule, ~3 100, quand l'outil donne la réponse : en pratique, **une à deux par minute**.

Groq retire des modèles sans prévenir, et Nova reçoit alors un 404 —
`llama-3.1-8b-instant` (résumé de l'historique) et `qwen/qwen3.6-27b` (vision)
sont partis ainsi en octobre 2026, remplacés par `qwen/qwen3.8-27b`. Pour voir
ce qui existe sur ton compte :

```powershell
(Invoke-RestMethod https://api.groq.com/openai/v1/models -Headers @{Authorization="Bearer $env:GROQ_API_KEY"}).data.id
```
Chaque schéma d'outil coûte ~76 tokens réels (mesuré) : `tool_topk` élevé fait
sauter le quota dès la première requête. Nova journalise une estimation avant
chaque appel, puis le **compte réel** de Groq après :

```
[LLM] Requete ~3820 tokens (28 outils exposes).
[LLM] Groq : 3838 tokens envoyes (0 en cache), 41 generes.
```

Les tokens « en cache » sont servis par le cache de prompt de Groq et
remboursés sur la limite par minute. Baisse `tool_topk` si tu vois des 429.

**Essai en cours : `tool_selection: "fixe"`.** Groq rembourse sur la limite
par minute les tokens d'un début de prompt déjà vu — mais seulement s'il est
identique, outils compris. Choisir les outils phrase par phrase rendait ce
cache inutile (0 token, mesuré). Le mode « fixe » envoie toujours le même jeu
(noyau + `outils_fixes`, 28 outils, même taille qu'avant) ; une phrase qui vise
nettement un autre outil (similarité ≥ 0,50) passe en sélection dynamique pour
elle seule. Sur les 32 phrases réelles de `nova.log`, le jeu fixe a tenu 32 fois.
Le cache, lui, dépend du serveur Groq qui répond : environ 1 requête sur 3 en a
profité (93 % du prompt) lors des mesures. Le bilan se lit dans `nova.log` :

```powershell
Select-String "tokens envoyes" nova.log | Select-Object -Last 20
```

Quand le quota est atteint, Groq dit combien de temps attendre. Si c'est court
(`groq_max_wait_s`, 20 s par défaut), Nova **attend Groq** au lieu de basculer
sur Ollama : la bascule a coûté 31 s une fois, 45 s puis abandon une autre, pour
une réponse moins bonne. Au-delà, elle bascule.

`gpt-oss` **réfléchit avant de répondre**, et cette réflexion est prise sur la
longueur maximale de la réponse. Trop de réflexion, et la réponse arrive vide :
c'est arrivé, Nova est restée muette. D'où `groq_reasoning_effort: "low"` — assez
pour une réponse vocale, et plus rapide. Si une réponse vide arrive quand même,
le journal en donne la cause (`[LLM] Groq : reponse VIDE (finish_reason=…)`,
`length` = réflexion trop longue) et Nova dit ce qu'elle a fait, ou demande de
répéter — jamais de silence.

### Langue : tu parles français, Nova répond en anglais

`voices-v1.0.bin` contient 50 voix, dont **une seule française** : `ff_siwis` —
contre 20 en anglais américain. Nova était donc au plafond de ce que Kokoro sait
faire en français ; aucun réglage de `kokoro_speed` ou d'`effect_preset` ne
rattrape ça. À l'écoute comparée, l'écart entre les deux langues est net.

Nova utilise donc **`af_heart`, une voix anglaise**, et répond en anglais. Tu
continues de lui parler en français : Whisper transcrit le français, le routeur
d'intentions reconnaît des tournures françaises, le wake word reste français.
Seule la **sortie** est anglaise.

La bascule est faite : ~290 chaînes traduites sur trois couches. Un test la
garde, `tests/test_langue_sortie.py` — il balaie les phrases renvoyées par les
outils et échoue si l'une redevient française. C'est nécessaire parce qu'une
phrase oubliée ne se remarque que le jour où son cas se produit : un outil qui
échoue une fois par mois, un quota atteint, un dossier introuvable.

**Ce qui reste français, volontairement** — chaque cas casserait quelque chose
s'il était traduit :

| Quoi | Pourquoi |
|---|---|
| Les 3 regex de `mail_tri.py` | elles reconnaissent des mails **français** (`facture`, `livraison`, `désabonnement`). Traduites, une facture passerait pour une publicité |
| `« éléments supprimés »`, `« courrier indésirable »` | des **noms de dossiers IMAP** sur un serveur français. Sans eux, plus de Corbeille trouvée — et la règle « jamais d'EXPUNGE sans COPY » ne tient plus |
| `« paramètres »`, `« démarre »`, `« arrête »`, `« ville météo »` | des valeurs comparées à **ta parole**, ou une clé de préférence déjà enregistrée sur disque |
| Les descriptions de schémas d'outils | elles partent au modèle, pas à la voix, et `test_non_regression_schemas` les verrouille |
| Les messages de `nova.log` et les commentaires | personne ne les entend |

Le piège de la bascule était `core/text_utils.py` : il injecte des mots dans le
texte **juste avant** la synthèse — `the link` pour une URL, ` equals ` pour `=`,
et 21 conversions LaTeX. C'est le nettoyeur partagé, invisible depuis les
outils : traduire fichier par fichier l'aurait laissé parler français au milieu
de phrases anglaises. Deux prompts faisaient la même chose en demandant
explicitement une réponse « en français » — celui de `analyze_screen` et celui
de `summarize_url`.

Dernier piège, que le balayage du code ne peut pas voir : **le texte des API**.
La météo demandait `lang=fr` à wttr.in, et disait « Sky: Ensoleillé » au milieu
d'une phrase anglaise — la voix écorchait le seul mot français. Elle demande
maintenant l'anglais (et donne demain, que « et demain ? » cherchait en vain sur
le web). Les outils qui puisent à des sources **françaises** — `wikipedia`
(fr.wikipedia), `define` (dictionnaire français), `news` (franceinfo, Le Monde)
— sont dans `RAW_RESULT_TOOLS` : leur texte n'est jamais lu tel quel, le modèle
le reformule toujours, en anglais.

`FAILED:` a remplacé `ECHEC :` comme préfixe d'échec. C'est un contrat entre les
outils et le cerveau (voir CLAUDE.md §3) : le marqueur est **parlé**, et les deux
prompts de `brain.py` apprennent au modèle à le repérer.

Pour revenir au français : `voice: "ff_siwis"` + `kokoro_lang: "fr-fr"`, la table
`pronunciation:` française gardée en commentaire dans `config.yaml`, et les deux
prompts de `core/brain.py` (chercher `reponds TOUJOURS en ANGLAIS`).

### Comparer des voix

Ça se tranche à l'oreille, pas sur une fiche technique :

```powershell
python essai_voix.py --liste     # ce qui est disponible sur cette machine
python essai_voix.py             # synthétise tout dans essais_voix/
```

Le banc fait dire les **mêmes phrases** à chaque candidat, en les passant par le
vrai nettoyage de Nova (`core/text_utils.py`) — pas par du texte propre. Un
dossier par voix, un `TOUT.wav` par dossier à écouter d'affilée, et
`essais_voix/resultats.md` avec les temps.

Deux choses qu'il mesure et qu'on oublie en écoutant des démos :

- **Le facteur temps réel** (synthèse ÷ durée audio). Sous 1, le moteur produit
  plus vite qu'on ne l'écoute : le pipeline par phrases tient et la voix démarre
  dès la première phrase. Au-dessus, elle prend du retard et le pipeline ne sert
  plus à rien. La mesure se fait **à chaud** — un moteur GPU paie son chargement
  au premier appel, et Nova ne le paie qu'une fois au démarrage.
- **Le besoin du dictionnaire `pronunciation:`.** C'est une béquille écrite pour
  Kokoro. La phrase 5 est synthétisée brute *et* corrigée : si un moteur dit
  « Opera GX » correctement tout seul, la table disparaît avec lui.

Candidats par défaut, tous gratuits : les 15 voix féminines anglaises de Kokoro
et la française, F5-TTS en clonage local sur `ma_voix.wav`, et les voix SAPI de
Windows comme plancher. Les entrées `croise__*` font lire du **français** par une
voix **anglaise** — Kokoro sépare le timbre de la prononciation, alors on a
essayé ; à l'écoute la voix garde l'accent de sa langue d'origine, donc la piste
est abandonnée. Elles restent dans le banc pour ne pas la retenter. `edge-tts` s'ajoute
avec `pip install edge-tts` — gratuit et sans clé, mais c'est le seul candidat
qui envoie le texte hors de la machine.

Ajouter un moteur : une entrée dans `CANDIDATS`, en bas de `essai_voix.py`.

### Comparer des détecteurs d'entrée (Alkove)

[Alkove](https://github.com/alkove-ai/alkove) n'est **pas du TTS** : c'est un SDK
voix d'*entrée*, local, Apache-2.0 (wake word, VAD, isolation de voix, empreintes).
Nova l'utilise pour le **barge-in** (Focus + Timbre, `core/voiceprint.py`), épinglé
à `alkove==0.3.2` dans `requirements.txt`. `essai_alkove.py` a servi à le choisir :
il compare ses détecteurs à ce que Nova faisait avant.

```powershell
python essai_alkove.py --wake --barge
```

Résultats du dernier essai (alkove 0.3.2) — **sur corpus de synthèse et UN extrait
réel de ta voix**, donc des indications, pas une preuve :

- **Wake word.** La veille actuelle (Whisper `small` puis `WakeDetector`) ne
  reconnaît « Nova » que 8 fois sur 20 en voix de synthèse française : Whisper
  entend « nouveau », « nouvelle ». Ton `nova.log` montre la même confusion avec ta
  vraie voix (« nous va », « nouvelle », « lovah »). Spot, en contexte `anywhere`,
  en trouve 20 sur 20, pour ~2 % d'un cœur CPU et 0 déclenchement sur 3 min de bruit.
  Mais il se trompe 4 fois sur 25 sur des phrases françaises, dont les trois qui
  contiennent « nova » ou y ressemblent (« supernova », « Casanova », « innovation »).
  Et le contexte `pause` rate « hey nova » : il exige un silence avant le mot.
- **Barge-in sur haut-parleurs.** Le VAD seul coupe Nova sur sa propre voix dans
  100 % des cas simulés. L'empreinte resemblyzer actuelle n'a aucun faux positif
  mais **rate aussi ta voix seule** : à 0,8 s, l'instant où Nova décide, tu scores
  0,61 pour un seuil de 0,75. Alkove Focus + Cue seul ne règle rien (Cue déclenche
  sur l'écho, même atténué de 17 dB). « VAD de Nova + `Timbre.verify(level="strict")`
  sur 1,5 s » semblait parfait sur un seul extrait ; sur 6 vraies phrases au micro
  BIRO il s'effondre quand l'écho monte (6/6, 3/6, 0/6). Le candidat retenu est une
  **fenêtre glissante** (Focus + Timbre sur les 1,5 dernières secondes, toutes les
  0,25 s) : 0 faux positif, 6/6, 6/6, 5/6, latence 0,8 à 1,3 s. Piège : le niveau
  `balanced` accepte à 0,30 un extrait court d'une voix étrangère. Détail, limites
  et plan d'implémentation : `docs/plan-barge-in.md`.

- **Wake word sur ta VRAIE voix (micro BIRO UM1) : le verdict s'inverse.** Les chiffres
  de synthèse ci-dessus sur-estiment le défaut de la veille : de près, Whisper +
  `WakeDetector` te reconnaît 5 fois sur 5. Son vrai défaut est la **distance** : de
  loin il n'entend que 2 « Nova » sur 6 (« au revoir », « nouveau »). Spot, lui,
  en trouve 5 sur 6, mais se déclenche sur 5 phrases sans le mot sur 10 (« supernova »,
  « Casanova », « innovation », « novembre », « ça nous va ») : ses scores se
  chevauchent avec ceux de tes « Nova » lointains, aucun seuil ne les sépare. Calibré
  sur tes 3 prises, il est plus strict mais rate alors plus de « Nova » lointains.
  Spot ET Whisper donne exactement Whisper seul. **Spot n'est donc pas retenu.**
- **Le levier qui marche : le biais de vocabulaire de Whisper en veille.** Avec
  `initial_prompt` (celui de `stt.initial_prompt`, déjà dans `config.yaml`), la veille
  passe de 2/6 à **6/6 de loin**, sans rien perdre de près, et sans nouveau faux
  déclenchement (ta pièce, bruits brefs, 31 voix de tiers). `core/transcriber.py`
  désactivait ce prompt en veille ; il est maintenant actif dans les deux modes
  (`tests/test_transcriber_veille.py` le verrouille).

Limites : l'écho de Nova est simulé (pas ta pièce), `ma_voix.wav` ne dure que 5,7 s
(3 s pour l'enrôlement, 2,7 s pour le test), le tirage « de validation » ne change
que le bruit et la réverbération. Le mode `--live` (ton micro, tes haut-parleurs)
existe mais n'a pas été exécuté.

**Le test qui compte pour la veille : ta voix.** Ferme Nova, puis :

```powershell
.\venv\Scripts\activate
python lister_micros.py                             # repère ton micro
python essai_alkove.py --enregistre --micro biro    # ~5 min, guidé
python essai_alkove.py --reel                       # ré-évalue sans réenregistrer
```

`--micro` prend un morceau du nom (« biro ») ou un index. Sans lui, le banc utilise
le micro de `config.yaml` (`mic.name`) : si tu as changé de micro, **change aussi
cette ligne**, sinon Nova écoute toujours l'ancien.

Il enregistre 14 prises « Nova » (dont 6 depuis le fond de la pièce), 10 phrases
sans le mot (les presque-homophones comptent) et 20 s de silence, sur le **même
micro que Nova**. Les 3 premières prises calibrent Spot sur ta voix et sont exclues
de l'évaluation. Les fichiers vont dans `essais_alkove/voix/`, ignoré par git : ce
sont des enregistrements de ta voix. Le chemin d'enregistrement a été testé avec un
enregistreur factice ; l'ouverture réelle du micro ne l'a pas été.

---

## Architecture

```
agent.py                 orchestration : boucle audio, systray, fenêtre, raccourcis
diag_mail.py             diagnostic des boîtes mail (lecture seule)
diag_micro.py            diagnostic du micro
core/
  listener.py            micro (flux WASAPI permanent) + découpage des phrases
  vad.py                 VAD Silero ONNX + machine à états de fin de phrase
  transcriber.py         faster-whisper (modèle léger en veille, large en conversation)
  wake.py                détection tolérante du wake word
  voiceprint.py          empreinte vocale Alkove (barge-in réservé à ta voix)
  brain.py               LLM, mémoire, sélection et enchaînement des outils
  speaker.py             TTS Kokoro, streaming par phrases, cache, effets
  text_utils.py          nettoyage du texte (écran / voix)
  context.py             fenêtre active injectée dans le contexte
  intent_router.py       réponses locales instantanées (heure, volume, média…)
  ui_bridge.py           pont Python → interface (messages, états, panneaux)
  config.py              chargement config.yaml + overrides
  tools/
    registry.py          agrégation des outils (ne se modifie jamais)
    plugin_api.py        Tool + make_schema
    plugin_loader.py     découverte automatique des plugins
    app_registry.py      table unique des applications (ouvrir + fermer)
    mail_tri.py          lecture IMAP, classement et déplacement des mails
    plugins/             UN FICHIER = DES OUTILS  ← ajoute les tiens ici
ui/index.html            interface (visualiseur, chat, réglages, panneaux)
tests/                   tests unitaires
docs/                    analyse, correctifs, coût API, schéma d'architecture
.nova_cache/             vecteurs d'outils en cache (régénéré automatiquement)
```

`docs/nova-architecture.excalidraw` donne le même flux **en image** : du micro à
la voix, en quatre bandes (entrée audio, bascule veille/conversation, cerveau,
sortie), avec à part les threads et les invariants à ne pas casser. Pour
l'ouvrir : [excalidraw.com](https://excalidraw.com) → *Ouvrir* → glisse le
fichier.

**Il se met à jour en même temps que le code**, et il ne s'édite pas à la main :
`docs/gen_schema.py` décrit la mise en page en une centaine de lignes lisibles
et régénère les ~5 000 lignes de JSON.

```powershell
python docs/gen_schema.py
```

Le script garantit ce qu'une édition manuelle rate : identifiants et graines
uniques, liaisons posées dans les deux sens, points de flèche relatifs — et il
vérifie tout ça avant d'écrire. La graine aléatoire étant fixe, régénérer sans
rien changer redonne un fichier identique (donc pas de diff parasite). Reste à
regarder le résultat : la vérification structurelle ne voit pas deux boîtes qui
se chevauchent.

Le reste de `docs/` explique le *pourquoi* de l'état actuel : `analyse-2026-08.md`
(revue et feuille de route), `analyse-2026-10.md` (structure, quota et latence
mesurés, essai du cache de prompt), `correctifs-2026-08.md` (chaque bug corrigé et la
raison de la forme du correctif), `cout-api-claude.md` (coût d'un passage à
l'API Claude).

### Ajouter un outil

Dépose un fichier dans `core/tools/plugins/` qui expose une liste `TOOLS`.
Rien d'autre à modifier — voir `plugins/fun.py` comme modèle et
`plugins/README.md` pour le détail.

---

## Tests

```powershell
python -m unittest discover -s tests -v
```

Environ 265 tests. Ceux qui dépendent de modules lourds (pyautogui,
sounddevice…) se désactivent automatiquement s'ils ne sont pas installés —
lance-les depuis le venv du projet pour les avoir tous. Aucun test n'écrit dans
tes vrais dossiers, n'appelle de modèle ni ne touche à une boîte mail.
`python tests/lance_sous_filet.py` lance les mêmes tests avec tous les vrais
outils bloqués : à préférer après avoir ajouté un test.

Les suites les plus utiles à garder vertes :

| Fichier | Ce qu'il protège |
|---|---|
| `test_mail_tri.py` | qu'aucune facture ni code de connexion ne parte à la corbeille |
| `test_brain_chaining.py` | la mémoire des actions et le format de l'historique |
| `test_listener_lock.py` | l'absence d'interblocage sur le micro |
| `test_confirmation.py` | qu'un « non » n'exécute jamais l'action |
| `test_mail_panneau.py` | que tout décocher ne déplace rien, et que lire ne marque pas comme lu |
| `test_registry.py` | qu'aucun schéma d'outil n'a changé sans qu'on le veuille |
| `test_langue_sortie.py` | qu'aucune phrase d'outil n'est redevenue française |
| `test_speaker_espeak.py` | qu'un plantage d'espeak-ng ne fasse plus perdre la fin d'une réponse |

---

## Dépendances

`pip install -r requirements.txt`, **après** avoir installé torch en version
CUDA (voir l'en-tête du fichier). Les fonctionnalités optionnelles y sont
listées en commentaire, à installer seulement si tu les utilises.

**Kokoro tourne sur le GPU** (`onnxruntime-gpu`) : 0,37 s par phrase contre
1,42 s sur CPU au banc d'essai, ~600 Mo de VRAM. Deux pièges, documentés dans
`requirements.txt` et `core/speaker.py` :
- pip réinstalle `onnxruntime` (CPU) par-dessus, car faster-whisper et
  kokoro-onnx l'exigent. Après un `pip install -r`, refais
  `pip uninstall -y onnxruntime onnxruntime-gpu` puis
  `pip install onnxruntime-gpu==1.26.0` ;
- le venv contient trois cuDNN (torch 9.1, ctranslate2 9.10, nvidia 9.23) qui
  ne se mélangent pas. Kokoro utilise celui de torch, chargé par chemin
  complet ; le 9.23 cassait l'import de torch.

Si le GPU fait défaut, Kokoro repasse sur le CPU et le journal le dit. Seule
exception : une erreur interne de cuDNN arrête le processus net, sans rien à
rattraper. Dans ce cas, mets `tts.device: "cpu"`.

Fichiers de modèles à placer à la racine : `kokoro-v1.0.onnx`,
`voices-v1.0.bin`. Le VAD `silero_vad.onnx` vit dans `core/`. Les modèles d'Alkove
(barge-in, 2,9 Mo) sont, eux, **versionnés** dans `models/alkove/` : pas de
téléchargement, et ils doivent correspondre à la version épinglée d'Alkove.

**Les trois premiers ne sont pas versionnés** (voir `.gitignore`, qui écarte aussi
`venv/`, `nova.log`, `.nova_cache/` et ton empreinte vocale). Après un clone,
remets donc `kokoro-v1.0.onnx` et `voices-v1.0.bin` à la racine, et
`silero_vad.onnx` dans `core/` — sinon Nova s'arrête au chargement du VAD.
Sources : les deux fichiers Kokoro sont dans les *releases* de
<https://github.com/thewh1teagle/kokoro-onnx> (`model-files-v1.0`), et
`silero_vad.onnx` dans <https://github.com/snakers4/silero-vad>
(`src/silero_vad/data/`).

Kokoro passe chaque phrase par **espeak-ng** (fourni par `espeakng-loader`, appelé
via ctypes) pour la convertir en phonèmes. C'est du code natif à variables
globales : une violation d'accès y a déjà été vue (`[TTS] ... access violation
writing ...`), et phonemizer gardant une seule instance en cache, **toutes** les
phrases suivantes échouaient — la fin de la réponse n'était jamais dite. Nova
remplace maintenant l'instance corrompue et retente la phrase une fois
(`[TTS] espeak-ng a plante (...) : instance remplacee`, avec la phrase en
cause), et ne lance jamais deux synthèses en même temps. La cause est connue : à
la fermeture, phonemizer libère la DLL d'espeak pendant que Nova parle encore.
Fermer Nova coupe donc sa parole d'abord. Si la ligne revient **hors** d'une
fermeture, c'est un autre bug : la phrase notée dans le journal est la piste.

---

## Sécurité

- Les actions sensibles (fermer une app, écrire un fichier, envoyer un e-mail,
  trier des mails, éteindre le PC) demandent une **confirmation vocale** si
  `llm.confirm_destructive: true`. Nova dit quelle action, et pour un e-mail à
  qui et sur quel objet. Au moindre mot de refus (« non », « pas », « annule »),
  elle annule, même si la phrase contient aussi « d'accord ».
- Les fichiers sont limités au périmètre déclaré dans `files:` — toute
  tentative en dehors est refusée, y compris via `..`.
- Les mails ne sont jamais effacés définitivement, ni marqués comme lus par un
  compte rendu (`BODY.PEEK`), et Nova n'envoie aucune réponse.
- Un outil qui échoue le **dit** : `open_app` renvoie un échec explicite plutôt
  que de prétendre avoir ouvert une application inexistante.
- Coin haut-gauche de l'écran = arrêt d'urgence de la souris (pyautogui).
- Toutes les actions sont tracées dans `nova.log` (fichier rotatif), y compris
  quand Nova tourne sans console.
- Les secrets sont lus depuis l'environnement et ne sont jamais journalisés.
