# NOVA sur l'API Claude — estimation de coût

*Calculs basés sur les tokens **réellement mesurés** dans `nova.log` :
`[LLM] Requete ~4533 tokens (26 outils exposes)`, schémas à ~108 tokens pièce,
prompt système 1 631 tokens, prompt de relance 172 tokens.
Tarifs officiels au 18 août 2026.*

---

## 1. La contrainte qui disparaît

| | Groq (palier gratuit) | Claude API (palier Start) |
|---|---|---|
| Tokens d'entrée / minute | **6 000** | **2 000 000** |
| Requêtes / minute | 30 | 1 000 |

Le mur qui t'oblige aujourd'hui à rogner sur les outils n'existe plus : **333 fois
plus de marge**. La question n'est plus « combien d'outils puis-je me permettre »
mais « combien ça coûte ».

---

## 2. Le résultat contre-intuitif

Ta sélection sémantique d'outils a été construite pour contourner la limite Groq.
Sur Claude, **elle coûte plus cher qu'envoyer les 81 outils**.

La raison est le cache de prompt : Claude facture un préfixe déjà vu **0,1×** le
prix d'entrée. Le préfixe de Nova (prompt système + définitions d'outils) est
parfaitement stable… *sauf* si la liste d'outils change à chaque requête. Or un
cache ne se déclenche que sur un préfixe **100 % identique** — ta sélection
`embedding` le casse à chaque demande.

| Configuration | Tokens facturés par appel | Coût /mois (Sonnet 5, 100 demandes/j) |
|---|---|---|
| 26 outils, sélection dynamique (actuel) | 4 439 plein tarif | **51 $** |
| 34 outils (topk 18 restauré) | 5 303 plein tarif | **60 $** |
| 81 outils, sans cache | 10 379 plein tarif | **108 $** |
| **81 outils, avec cache** | **~1 038 effectifs** | **38 $** |

Tous les outils, tout le temps, **et** un tiers moins cher que ta config actuelle.

---

## 3. Coût mensuel selon le modèle et le volume

*81 outils + cache activé. « Demande » = une phrase que tu adresses à Nova,
soit ~1,6 appel au modèle en moyenne (certaines s'arrêtent à 1, un enchaînement
en fait 2).*

| Modèle | 30 demandes/j | 100 demandes/j | 300 demandes/j |
|---|---|---|---|
| **Haiku 4.5** ($1 / $5) | 5,71 $ | **19,03 $** | 57,10 $ |
| **Sonnet 5** ($2 / $10) | 11,42 $ | **38,06 $** | 114,19 $ |
| **Opus 5** ($5 / $25) | 28,55 $ | **95,16 $** | 285,48 $ |

Ramené à l'unité :

| Modèle | Coût d'une demande | Demandes pour 1 $ |
|---|---|---|
| Haiku 4.5 | 0,63 centime | **158** |
| Sonnet 5 | 1,27 centime | **79** |
| Opus 5 | 3,17 centimes | **32** |

100 demandes par jour, c'est déjà un usage nourri : une commande toutes les six
minutes sur une journée de dix heures.

---

## 4. Ce qui fait vraiment varier la facture

Le poste dominant n'est ni le modèle ni le nombre d'outils, mais **la fréquence
d'écriture du cache**. Le cache dure 5 minutes ; chaque salve d'utilisation en
paie une (à 1,25× le prix d'entrée).

*Sonnet 5, 81 outils, 100 demandes/jour :*

| Rythme d'utilisation | Coût mensuel |
|---|---|
| Demandes très espacées (cache jamais chaud) | 96 $ |
| Sporadique (1 écriture / 2 demandes) | 58 $ |
| **Par salves (1 écriture / 4 demandes)** | **38 $** |
| Soutenu (1 écriture / 10 demandes) | 26 $ |

Si ton usage est très dispersé, le **cache 1 heure** (2× à l'écriture au lieu de
1,25×, mais douze fois moins d'écritures) devient nettement plus intéressant.

**Vision** (`analyze_screen`) : une capture ≈ 1 500 tokens, soit 0,15 centime en
Haiku, 0,30 en Sonnet. Cent analyses d'écran par mois coûtent moins de 50 centimes.
Négligeable.

**Coût nul** pour tout le reste : Whisper, Silero, Kokoro et les embeddings
tournent en local. Seuls les appels au cerveau sont facturés.

---

## 5. Ce qu'il faudrait changer dans le code

Le portage n'est pas qu'un changement d'URL — trois points conditionnent les
chiffres ci-dessus.

**a) Repasser en `tool_selection: "all"`.** Contre-intuitif après tout ce qu'on a
fait, mais c'est ce qui rend le cache possible. La sélection sémantique redevient
utile uniquement si tu reviens un jour sur un fournisseur à quota serré.
Bénéfice au passage : Nova ne peut plus « rater » un outil que le sélecteur
n'aurait pas remonté.

**b) Sortir le profil utilisateur du bloc caché.** Aujourd'hui `brain.__init__`
concatène les faits mémorisés dans `_system_prompt`. Chaque nouveau `remember`
modifierait le préfixe et invaliderait le cache. Il faut le passer en premier
message de la conversation, *après* le point de césure du cache.

**c) Placer `cache_control` sur le dernier outil du tableau `tools`.** La
hiérarchie est `tools → system → messages` : marquer la fin des outils met en
cache les définitions **et** le prompt système d'un coup.

Note : **Haiku 4.5 exige au minimum 4 096 tokens** pour qu'un cache se déclenche.
Avec 81 outils (10 379) c'est large ; avec seulement 16 outils (3 359) le cache ne
partirait pas du tout. Sonnet 5 descend à 1 024, Opus 5 à 512.

Le reste du portage est mécanique : `messages.create` au lieu de l'endpoint
OpenAI, `input_schema` au lieu de `parameters`, et les blocs `tool_use` /
`tool_result` au lieu de `tool_calls` / `role: "tool"`. Ton `_flatten_for_ollama`
montre que l'architecture supporte déjà plusieurs sérialisations : il suffirait
d'un troisième adaptateur.

---

## 6. Recommandation

**Haiku 4.5, tous les outils, cache 5 minutes : ~19 $/mois** pour 100 demandes
par jour. Nova ne fait presque que du routage d'outils et des phrases de
confirmation courtes — Haiku suffit largement pour ça, et il est trois fois plus
rapide qu'Opus, ce qui compte pour un assistant vocal.

Garde Sonnet 5 en tête si tu la sollicites sur du raisonnement réel (résumer un
PDF de cours, analyser une copie d'écran complexe) : le doublement du prix reste
modeste en valeur absolue. Une piste hybride existe déjà dans ton architecture —
`intent_router` traite le trivial en local, `groq_model_fast` prévoit un modèle
léger : router Haiku par défaut et n'escalader vers Sonnet que sur les demandes
de raisonnement diviserait encore la facture.

**Opus 5 n'a pas d'intérêt ici.** Cinq fois le prix de Haiku pour une tâche qui
consiste à choisir entre 81 fonctions et confirmer en une phrase.

---

## 7. Ordre de grandeur, pour situer

À 100 demandes par jour, tous les jours :

- Haiku : **19 $/mois** — environ deux cafés par semaine
- Sonnet : **38 $/mois**
- Opus : **95 $/mois**

Et tu peux plafonner la dépense : le palier Start applique un plafond mensuel de
500 $, et tu peux fixer le tien plus bas dans la console.

---

*Sources : [tarifs Claude](https://platform.claude.com/docs/en/about-claude/pricing),
[cache de prompt](https://platform.claude.com/docs/en/build-with-claude/prompt-caching),
[limites de débit](https://platform.claude.com/docs/en/api/rate-limits).*
