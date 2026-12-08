# Plan — barge-in sur haut-parleurs

*Préparé et **implémenté** le 25 octobre 2026 (commits « Barge-in step 1 » à
« step 6 »). Décisions de l'utilisateur : latence ~1 s acceptée, `alkove==0.3.2`
épinglé, modèles embarqués dans `models/alkove/`. Voir §7 pour ce que
l'implémentation a appris de plus que ce plan.*

---

## 1. Le problème

Le barge-in, c'est pouvoir couper Nova en lui parlant pendant qu'elle parle.
Sur haut-parleurs, le micro entend **sa propre voix** : un détecteur de parole
seul se déclenche sur elle et la coupe sans que tu aies rien dit.

Aujourd'hui, avec `barge_in.enabled: true` :

- **VAD seul** — Nova se coupe elle-même dans 100 % des cas simulés.
- **VAD + empreinte resemblyzer** (`voiceprint.enabled: true`) — plus d'auto-coupure,
  mais elle **ne te reconnaît pas non plus**. Elle décide après 0,8 s de parole ;
  à cette durée tu scores 0,61 pour un seuil de 0,75. Et `voice_profile.npy` a été
  enrôlé sur l'ancien micro : il ne te reconnaît même plus quand tu parles seul (0/6).
- **Repli dangereux** — si l'empreinte est demandée mais indisponible, `agent.py`
  retombe sur le VAD seul, donc sur l'auto-coupure systématique.

## 2. Ce qui a été mesuré

`python essai_alkove.py --barge` — écho de Nova **simulé**, **6 vraies phrases** de
ta voix enregistrées au micro BIRO UM1 (4 autres pour l'enrôlement). Niveau d'écho
relatif à ta voix au micro : ×0,5 = Nova moitié moins forte que toi.

| Détecteur | Écho seul (FP) | Toi sur Nova ×0,5 | ×1 | ×2 | Toi seul | Autre voix (FP) |
|---|---|---|---|---|---|---|
| VAD seul (actuel) | 9/9 | coupée avant toi | idem | idem | 6/6, 0,5 s | 2/2 |
| VAD + resemblyzer (actuel) | 0 | 0/6 | 0/6 | 0/6 | 0/6 | 0 |
| VAD + Timbre `strict`, accumulé | 0 | 6/6 | 3/6 | 0/6 | 6/6, 1,6 s | 0 |
| Alkove Focus + Cue seul | 5/9 | 6/6 | 4/6 | 2/6 | 6/6 | 2/2 |
| **Fenêtre glissante + Focus + Timbre** | **0** | **6/6, 0,8 s** | **6/6, 0,9 s** | **5/6, 1,3 s** | 6/6, 1,0 s | **0** |

Deux leçons de ce tableau, chacune corrigeant une conclusion antérieure :

- **Un seul extrait de test trompait.** Avec `ma_voix.wav` (2,7 s), « VAD + Timbre »
  faisait 9/9. Avec 6 vraies phrases, il s'effondre quand l'écho monte.
- **La cause est mécanique, pas le modèle.** `wait_for_speech` accumule l'audio
  depuis le *début* de la parole détectée. Quand Nova parle, cette parole commence
  sur son écho, avant toi : la fenêtre vérifiée est surtout de l'écho, elle est
  rejetée, et tout repart de zéro pour 1,5 s de plus. Ta phrase est souvent finie
  avant. Une **fenêtre glissante** (les 1,5 dernières secondes, revérifiées toutes
  les 0,25 s) s'aligne sur ta voix dès qu'elle domine.

**Limite majeure** : l'écho est synthétique. Le test réel est `--live` (§5).

## 3. Conception retenue (sous réserve du test live)

### 3.1 Détection
- Le moniteur lit la file micro comme aujourd'hui : `_read_lock`, et il **rend la
  main** sur `_yield_request` (invariant d'interblocage, `test_listener_lock.py`).
- **Focus en flux continu** avec ton empreinte : un `alkove.Processor` alimenté
  chunk par chunk, une seule fois par échantillon. Le prototype du banc refait
  passer Focus sur chaque fenêtre (91 s de calcul pour 38 runs) : inacceptable en
  temps réel, inutile en flux.
- Tampon circulaire de 1,5 s de **sortie de Focus**. Tous les 0,25 s, si le VAD a
  vu de la parole sur au moins la moitié de la fenêtre :
  `Timbre.verify(empreinte, timbre.embed(fenêtre, source="focus"), level="strict")`.
- **`strict`, jamais `balanced`** : `balanced` adapte son seuil à la quantité de
  voix et accepte une voix étrangère à 0,30 sur 1,5 s.

### 3.2 Ne pas perdre ta phrase
Aujourd'hui, l'audio consommé par le moniteur est perdu, et `set_muted()` purge la
file à la reprise. Décision à ~1 s : « Nova stop, ouvre plutôt Chrome » arriverait
sans son début. Le moniteur doit **rendre son audio brut** (tampon ~3 s) et
`record_utterance` doit le reprendre en pré-roll, sans purge entre les deux.

### 3.3 Repli sûr
Empreinte indisponible (Alkove absent, profil manquant, profil d'une autre version
de Timbre) ⇒ **barge-in désactivé**, avec un log clair. Jamais de retour silencieux
au VAD seul. Une option explicite `barge_in.casque: true` pourra autoriser le VAD
seul pour qui l'utilise au casque.

### 3.4 Un seul moniteur
`agent.py` contient **deux** implémentations du moniteur barge-in : dans `_say`
et dans `_respond_streaming_pipeline`. Étape préalable : les fusionner en une seule
méthode, sans changer le comportement, pour que le nouveau détecteur n'ait à être
branché qu'une fois.

### 3.5 Enrôlement
Remplacer `enroll_voice.py` (resemblyzer) par un enrôlement Timbre : 10 à 20 s de
parole, sur le **micro réellement utilisé**. Profil en JSON
(`Voiceprint.to_json()`), à ajouter au `.gitignore`. `Voiceprint.from_json`
renvoie `None` pour une autre version de Timbre : Nova doit alors demander un
nouvel enrôlement, pas planter.

## 4. Décisions à prendre (par toi)

1. **Latence acceptable ?** ~0,8–1,3 s entre le début de ta phrase et la coupure,
   contre 0,5 s pour le VAD seul (qui ne marche pas sur haut-parleurs).
2. **Dépendance Alkove.** `pip install alkove`, roues natives, numpy seulement,
   Apache-2.0 — mais en **preview 0.x** : l'API peut casser à chaque version
   mineure. À épingler (`alkove==0.3.2`).
3. **Modèles hors ligne.** Par défaut Alkove télécharge ses 7 Mo de modèles depuis
   Hugging Face au premier lancement. Alternative : les embarquer dans le projet
   (`models/alkove/`, fichiers `.alk`, Apache-2.0) et dans `Nova.spec`. Recommandé :
   les embarquer — Nova ne dépend aujourd'hui d'aucun réseau pour l'audio.

## 5. Avant d'écrire une ligne : le test live

Ferme Nova, mets le volume habituel **sur haut-parleurs**, puis :

```powershell
python essai_alkove.py --live --micro biro
```

Quatre passes de ~10 s : deux où tu te tais (Nova se coupe-t-elle seule ?), deux
où tu parles par-dessus elle après ~3 s. La ligne qui compte est
`CANDIDAT glissant + Focus > Timbre`. Les enregistrements restent dans
`essais_alkove/live/` : chaque version future du détecteur sera rejouée dessus.

### Résultat du test live (25 octobre 2026, BIRO UM1 + haut-parleurs USB)

| Détecteur | Silence ×2 (doit rester « ok ») | Parole ×2 : coupée à | Latence estimée |
|---|---|---|---|
| VAD seul (actuel) | **se coupe seule ×2** | 1,6 s et 2,0 s, **avant toi** | — |
| resemblyzer (`voice_profile.npy`) | ok ×2 | **manqué ×2** | — |
| VAD + Timbre accumulé | ok ×2 | 5,8 s / 4,7 s | 1,5 à 3,1 s |
| Alkove Focus + Cue | ok ×2 | 4,4 s / 3,7 s | 0,5 à 1,7 s |
| **Candidat glissant + Focus + Timbre** | **ok ×2** | **4,6 s / 3,6 s** | **0,4 à 1,9 s** |

- **Écho réel faible** : 0,11 à 0,36 × ta voix au micro (le micro USB est près de ta
  bouche). C'est le régime « ×0,5 » de la simulation, le plus favorable.
- **Latence** : début de ta phrase estimé par deux méthodes (soustraction de la
  passe silence, sortie de Focus). Elles concordent sur la passe 2 (3,2 s) ;
  sur la passe 1 elles divergent (2,7 s et 3,9 s), d'où la fourchette.
- **Focus + Cue seul** fait aussi bien en live, plus simplement. Mais en simulation
  il se coupe dès que l'écho monte (×1, ×2) et **ne rejette pas une autre voix**
  (télé, tiers) — cas que le test live n'a pas couvert. Le candidat garde la marge.
- Échantillon : 2 passes de chaque. Enregistrements dans `essais_alkove/live/`.

## 6. Ordre d'implémentation

1. Fusionner les deux moniteurs de `agent.py` (aucun changement de comportement ;
   la suite de tests doit rester identique).
2. Repli sûr (§3.3) — utile même sans Alkove : il supprime l'auto-coupure.
3. Enrôlement Timbre + chargement du profil.
4. Détecteur glissant Focus + Timbre dans `core/listener.py`, rejoué sur
   `essais_alkove/live/` avant tout essai en conditions réelles.
5. Reprise de l'audio du moniteur dans `record_utterance` (§3.2).
6. Tests : détecteur avec vérification factice (doit déclencher sur une fenêtre
   alignée, pas sur l'écho), reprise d'audio, repli désactivé ; `test_listener_lock`
   doit rester vert.
7. README, schéma, `config.yaml` (`barge_in.voiceprint`).

Hors périmètre, noté pour plus tard : après une coupure, l'historique du cerveau
contient la réponse entière alors que tu n'en as entendu qu'une partie ; et Nova
attend la fin de la génération du LLM avant de réécouter (l'interrompre pourrait
laisser une chaîne d'outils à moitié exécutée).

## 7. Ce que l'implémentation a appris

- **L'empreinte apprenait le silence.** Enrôlée sur les prises brutes (~40 % de
  silence), elle acceptait l'écho de Nova écrasé par Focus à 0,55-0,64 : rejouée
  sur les enregistrements live, Nova se coupait seule dans les deux passes
  silencieuses. Le prototype du banc ne le montrait pas, il enrôlait sur des
  phrases rognées. Correctif : `voix_seule` (fenêtres de parole Silero), et
  `enroll_voice.py` refuse une empreinte qui reconnaît le silence de la pièce.
- **La reprise de phrase marche.** Sur `parole_0.wav`, sans elle Nova n'aurait eu
  que « C'était bien. » ; avec, « Ce midi, j'ai mangé raclette, c'était bon. J'ai
  pas mal de fromages et de charcuterie. »
- **Coût réel** : Focus en flux + Timbre toutes les 0,25 s ≈ 8 % d'un cœur
  pendant que Nova parle (le prototype, qui relançait Focus à chaque fenêtre,
  coûtait douze fois plus).
- **Rejeu du vrai code sur le test live** : aucune coupure dans les passes
  silencieuses ; coupures à 5,0 s et 3,7 s quand tu parles (début estimé entre
  2,7 et 3,9 s, puis 3,2 s).
