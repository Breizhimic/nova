# Nova

Assistant vocal pour Windows qui écoute, répond et agit sur le PC. Il tourne en
arrière-plan, se réveille sur un mot-clé et dispose de plus de 80 outils :
applications, fichiers, mails, web, écran, système. On lui parle en français,
elle répond en anglais : les voix anglaises de Kokoro sont nettement meilleures.

![Interface de Nova](docs/apercu.png)

## Fonctionnalités

- **Applications et fenêtres** : ouvrir, fermer, ancrer, changer de bureau
  virtuel, régler le volume par application.
- **Fichiers** : recherche tolérante aux fautes, lecture, création, OCR,
  résumé de PDF ou de document Word.
- **Musique** : lancer un titre dans l'application Deezer, puis vérifier que
  c'est bien lui qui joue.
- **Mails** : compte rendu trié (personnels, notifications, publicités) sur
  plusieurs boîtes IMAP, mise à la corbeille des publicités après validation.
- **Web** : réponses à partir de la page réellement lue, résumé d'URL,
  traduction, actualités, cours de bourse.
- **Écran** : description par un modèle de vision, lecture du texte par OCR local.
- **Organisation** : notes, tâches, minuteurs, agenda local avec rappels.
- **Mémoire** : ce que l'utilisateur demande de retenir est réutilisé d'une
  session à l'autre.
- **Demandes multiples** : « mets un minuteur et ouvre le bloc-notes » exécute
  les deux actions.

## Comment ça marche

```
micro ─► VAD (Silero) ─► transcription (faster-whisper)
                              │
                              ▼
          LLM (Groq, repli local Ollama) + sélection des outils par embeddings
                              │
                              ▼
          exécution des outils (plugins) ─► voix (Kokoro, sur GPU) + interface
```

- En veille, un petit modèle Whisper guette le mot-clé ; en conversation, un
  modèle plus gros prend le relais.
- Les outils sont des plugins : un fichier dans `core/tools/plugins/` suffit à
  en ajouter, sans toucher au registre.
- Une empreinte vocale fait que seule la voix de l'utilisateur peut
  interrompre Nova pendant qu'elle parle.
- La synthèse vocale passe de 1,4 s à 0,37 s par phrase en tournant sur le GPU.

## Sécurité

- Confirmation vocale avant toute action sensible (fermer une application,
  écrire un fichier, envoyer un mail ou un message, trier des mails, éteindre
  le PC). Nova annonce l'action et, pour un mail, le destinataire et l'objet ; au
  moindre mot de refus, elle annule.
- Accès aux fichiers limité aux dossiers déclarés dans `config.yaml`, y compris
  contre les chemins en `..`.
- Les mails ne sont jamais supprimés définitivement ni marqués comme lus.
- Les secrets sont lus dans les variables d'environnement et jamais journalisés.

## Stack

Python, faster-whisper, Silero VAD, Kokoro (ONNX Runtime GPU), Ollama, Groq,
sentence-transformers, pywebview, pystray.

## Installation

Windows avec un GPU NVIDIA recommandé. Installer d'abord PyTorch en version CUDA
([commande à copier ici](https://pytorch.org/get-started/locally/)), sinon la
voix tourne sur le processeur.

```powershell
python -m venv venv
.\venv\Scripts\activate
# installer PyTorch ici, puis :
pip install -r requirements.txt
setx GROQ_API_KEY "gsk_..."
```

Ouvrir un nouveau terminal pour que la clé soit prise en compte, puis :

```powershell
.\venv\Scripts\activate
python agent.py
```

Les modèles de voix (`kokoro-v1.0.onnx`, `voices-v1.0.bin`) et le VAD
(`core/silero_vad.onnx`) ne sont pas versionnés : voir
[docs/GUIDE.md](docs/GUIDE.md), section Dépendances. Il explique aussi un piège
d'ONNX Runtime à corriger pour garder la voix sur le GPU, et les autres clés
(mails, Discord).

## Tests

```powershell
python tests/lance_sous_filet.py
```

Environ 265 tests, lancés avec tous les vrais outils bloqués : aucun mail envoyé,
aucun fichier personnel touché.

## Documentation

- [docs/GUIDE.md](docs/GUIDE.md) : guide complet (utilisation, configuration, architecture)
- `docs/nova-architecture.excalidraw` : schéma du flux audio, à ouvrir sur excalidraw.com
