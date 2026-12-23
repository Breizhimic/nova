# NOVA sur l'API Claude : coût

*Refait le 23/12/2026. Remplace l'estimation d'août (Haiku 4.5, Sonnet 5, Opus 5),
dont les prix et la taille du prompt n'étaient plus bons. Montants en dollars,
hors taxes éventuelles.*

**Réponse courte : Haiku 5.5 coûte ~2,20 $ par mois pour 100 demandes par jour,
tous les jours. Sonnet 5.6 en coûterait ~44 : il ne tient pas dans 5 €.**

---

## 1. Ce qui est mesuré, ce qui est supposé

| Donnée | Valeur | Origine |
|---|---|---|
| Premier appel | 3 880 tokens | mesuré par Groq (4 requêtes, 3 810 à 3 980) |
| Relance | 1 848 tokens | mesuré par Groq (1 requête) |
| Réponse | 83 tokens | mesuré par Groq (5 requêtes, 31 à 172) |
| Appels par demande | 1,6 | supposé (repris de l'estimation d'août) |
| Tokens en plus chez Claude | +30 % | page des tarifs, pour les modèles « 4.7 and later » ; Haiku 5.5 n'y est pas nommé |

Cinq mesures, c'est peu. Avec une clé, l'outil de comptage d'Anthropic donnera
la vraie taille du prompt de Nova : c'est la première chose à vérifier.

## 2. Prix officiels (par million de tokens)

| Modèle | Entrée | Écriture cache 5 min | Lecture cache | Sortie |
|---|---|---|---|---|
| Haiku 5.5 (prompt jusqu'à 100 000 tokens) | 0,10 $ | 0,125 $ | 0,01 $ | 0,50 $ |
| Sonnet 5.6 | 2 $ | 2,50 $ | 0,10 $ | 10 $ |

## 3. Coût par mois

*Une demande = une phrase dite à Nova.*

| Scénario | 10 / jour | 30 / jour | 100 / jour | Demandes par jour pour 5 $ |
|---|---|---|---|---|
| **Haiku 5.5, Nova telle quelle (28 outils)** | **0,22 $** | **0,66 $** | **2,21 $** | **227** |
| Haiku 5.5, pire cas | 0,68 $ | 2,05 $ | 6,83 $ | 73 |
| Haiku 5.5, 83 outils, cache toujours froid | 0,44 $ | 1,32 $ | 4,39 $ | 114 |
| Sonnet 5.6, 28 outils | 4,41 $ | 13,23 $ | 44,10 $ | 11 |

Le pire cas suppose, à chaque demande : deux appels complets, 2 500 tokens
d'historique en plus et 300 tokens de réflexion par appel.

- **Le cache n'est plus nécessaire** pour tenir le budget. Il fait surtout
  baisser le coût des salves, et permettrait d'envoyer les 83 outils.
- **Whisper, Kokoro et la sélection d'outils restent gratuits** : ils tournent
  sur le PC. Les résumés d'historique et l'analyse d'écran ne sont pas comptés.

## 4. Ne jamais dépasser 5 €

Le calcul ne protège de rien, la limite de dépense si. La console permet de
fixer sa propre limite mensuelle sous le plafond du palier (500 $). L'achat
minimum de crédits est de 5 $. Les pages lues ne disent ni si ces crédits
expirent, ni comment se règle la recharge automatique : à regarder à l'achat.

## 5. Ce que ça change, au-delà du prix

- **Le mur du quota disparaît** : 2 000 000 tokens d'entrée par minute au palier
  Start, contre 8 000 chez Groq gratuit. Un compte neuf peut commencer dans un
  palier d'évaluation plus bas, dont les limites ne sont pas publiées.
- **La vitesse et la qualité ne sont pas mesurées.** Groq répond en ~1,5 s. Avant
  de basculer, rejouer une vingtaine de phrases de `nova.log` sur les deux et
  comparer l'outil choisi et le délai : moins d'un centime sur Haiku.

## 6. Ce qu'il faudrait changer dans le code

1. Un troisième fournisseur dans `brain.py`, à côté de Groq et d'Ollama, avec le
   SDK officiel `anthropic`. Groq reste disponible en repli.
2. Convertir les échanges : `input_schema` au lieu de `parameters`, blocs
   `tool_use` / `tool_result` au lieu de `tool_calls` / `role: "tool"`.
3. Lire la clé dans la variable d'environnement `ANTHROPIC_API_KEY`, comme pour
   Groq, jamais dans `config.yaml`.
4. Régler l'effort de réflexion au plus bas : elle retarde la voix.
5. Corriger d'abord un défaut connu : si le modèle écrit une phrase **avant**
   d'appeler un outil, la réponse finale peut s'afficher sans être dite.

---

*Sources, lues le 23/12/2026 :
[tarifs](https://platform.claude.com/docs/en/about-claude/pricing),
[cache de prompt](https://platform.claude.com/docs/en/build-with-claude/prompt-caching),
[limites de débit](https://platform.claude.com/docs/en/api/rate-limits).*
