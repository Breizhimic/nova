"""
Implementation des outils "built-in" de Nova (copiee a l'identique depuis l'ancien
registry.py lors de la migration vers l'architecture a plugins).

Ce module n'est PAS un plugin (il commence par "_") : il regroupe les fonctions
d'implementation et les schemas, que le plugin core/tools/plugins/builtins.py
enveloppe en outils. Ne pas appeler directement depuis le reste du code.
"""

import logging
import webbrowser

from core.tools import apps

log = logging.getLogger(__name__)


# --- Etat partage (minuteurs, alarmes, cles destructrices) ---
DESTRUCTIVE_KEYS = {"alt+f4", "ctrl+w", "ctrl+shift+w", "ctrl+q", "delete", "suppr", "ctrl+shift+t"}
_GENERIC_LABELS = {"minuteur", "minuterie", "timer", "réveil", "reveil", "alarme",
                   "chrono", "chronometre", "chronomètre", "dans 10 minutes", ""}
_ACTIVE_TIMERS = {}
_TIMER_ID = [0]
_ACTIVE_ALARMS = {}
_ALARM_ID = [0]

# --- Schemas des outils built-in (name -> schema), copies a l'identique ---
SCHEMAS = {'get_weather': {'type': 'function',
                 'function': {'name': 'get_weather',
                              'description': "Donne la météo actuelle d'une ville. A utiliser pour "
                                             'toute question sur la météo, la température, le '
                                             "temps qu'il fait.",
                              'parameters': {'type': 'object',
                                             'properties': {'city': {'type': 'string',
                                                                     'description': 'Nom de la '
                                                                                    'ville, ex: '
                                                                                    'Paris, Lyon, '
                                                                                    'Bordeaux'}},
                                             'required': ['city']}}},
 'get_datetime': {'type': 'function',
                  'function': {'name': 'get_datetime',
                               'description': "Retourne la date et l'heure actuelles. A utiliser "
                                              "TOUJOURS quand l'utilisateur demande l'heure, la "
                                              'date, le jour ou la semaine. Ne pas utiliser '
                                              'web_search ou open_url pour ca.',
                               'parameters': {'type': 'object', 'properties': {}}}},
 'open_app': {'type': 'function',
              'function': {'name': 'open_app',
                           'description': 'Ouvre une application installee sur le PC (navigateur, '
                                          'editeur, lecteur...). NE PAS utiliser pour une adresse '
                                          'web : utiliser open_url.',
                           'parameters': {'type': 'object',
                                          'properties': {'name': {'type': 'string',
                                                                  'description': 'Nom de '
                                                                                 "l'application, "
                                                                                 'ex: chrome, '
                                                                                 'vscode, '
                                                                                 'spotify'}},
                                          'required': ['name']}}},
 'close_app': {'type': 'function',
               'function': {'name': 'close_app',
                            'description': 'Ferme une application precise par son nom (ex: opera, '
                                           'chrome, bloc-notes). A utiliser pour fermer un '
                                           'programme plutot que press_key alt+f4 qui ferme la '
                                           'fenetre active.',
                            'parameters': {'type': 'object',
                                           'properties': {'name': {'type': 'string',
                                                                   'description': 'Nom de '
                                                                                  "l'application a "
                                                                                  'fermer, ex: '
                                                                                  'opera, chrome, '
                                                                                  'bloc-notes'}},
                                           'required': ['name']}}},
 'open_url': {'type': 'function',
              'function': {'name': 'open_url',
                           'description': 'Ouvre un SITE WEB (ex: youtube.com, google.com). A '
                                          "utiliser des qu'on veut aller sur un site, MEME si un "
                                          'navigateur precis est demande (ne PAS utiliser open_app '
                                          "pour un site). Le parametre 'browser' permet de cibler "
                                          "un navigateur precis (ex: 'opera gx', 'chrome').",
                           'parameters': {'type': 'object',
                                          'properties': {'url': {'type': 'string',
                                                                 'description': 'URL complete, ex: '
                                                                                'https://www.google.com '
                                                                                'ou youtube.com'},
                                                         'browser': {'type': 'string',
                                                                     'description': 'Navigateur '
                                                                                    'cible '
                                                                                    'optionnel, '
                                                                                    "ex: 'opera "
                                                                                    "gx', "
                                                                                    "'chrome', "
                                                                                    "'firefox'. "
                                                                                    'Vide = '
                                                                                    'navigateur '
                                                                                    'par defaut.'}},
                                          'required': ['url']}}},
 'web_search': {'type': 'function',
                'function': {'name': 'web_search',
                             'description': 'Fait une recherche sur le web (ouvre les resultats '
                                            'dans le navigateur). Peut cibler un site precis via '
                                            "'site' (ex: wikipedia, youtube, github).",
                             'parameters': {'type': 'object',
                                            'properties': {'query': {'type': 'string',
                                                                     'description': 'Les mots-cles '
                                                                                    'a rechercher'},
                                                           'site': {'type': 'string',
                                                                    'description': 'Site a cibler, '
                                                                                   'optionnel. Ex: '
                                                                                   "'wikipedia', "
                                                                                   "'github', "
                                                                                   "'stackoverflow'."}},
                                            'required': ['query']}}},
 'create_note': {'type': 'function',
                 'function': {'name': 'create_note',
                              'description': 'Cree une NOUVELLE note NOMMEE. Le nom est '
                                             "OBLIGATOIRE. Si l'utilisateur ne donne pas de nom "
                                             "('prends note de...'), demande-lui d'abord comment "
                                             "nommer la note AVANT d'appeler cet outil ; n'utilise "
                                             'JAMAIS le contenu comme nom.',
                              'parameters': {'type': 'object',
                                             'properties': {'name': {'type': 'string',
                                                                     'description': 'Le nom de la '
                                                                                    'note, ex: '
                                                                                    "'courses', "
                                                                                    "'idées "
                                                                                    "projet'"},
                                                            'content': {'type': 'string',
                                                                        'description': 'Contenu '
                                                                                       'initial '
                                                                                       'optionnel '
                                                                                       'de la '
                                                                                       'note'}},
                                             'required': ['name']}}},
 'add_to_note': {'type': 'function',
                 'function': {'name': 'add_to_note',
                              'description': 'Ajoute une ligne a une note EXISTANTE identifiee par '
                                             "son nom exact. Ex: 'ajoute du lait à courses' -> "
                                             "name='courses', content='du lait'.",
                              'parameters': {'type': 'object',
                                             'properties': {'name': {'type': 'string',
                                                                     'description': 'Nom exact de '
                                                                                    'la note a '
                                                                                    'modifier'},
                                                            'content': {'type': 'string',
                                                                        'description': "Ce qu'il "
                                                                                       'faut '
                                                                                       'ajouter'}},
                                             'required': ['name', 'content']}}},
 'list_notes': {'type': 'function',
                'function': {'name': 'list_notes',
                             'description': 'Donne la liste des notes existantes par leur nom. '
                                            "Pour 'quelles notes j'ai', 'liste mes notes'.",
                             'parameters': {'type': 'object', 'properties': {}}}},
 'read_note': {'type': 'function',
               'function': {'name': 'read_note',
                            'description': "Lit le contenu d'une note nommee. Pour 'qu'est-ce "
                                           "qu'il y a dans courses', 'lis-moi la note courses'.",
                            'parameters': {'type': 'object',
                                           'properties': {'name': {'type': 'string',
                                                                   'description': 'Nom exact de la '
                                                                                  'note a lire'}},
                                           'required': ['name']}}},
 'set_timer': {'type': 'function',
               'function': {'name': 'set_timer',
                            'description': "Lance une minuterie qui notifie l'utilisateur (son + "
                                           'notification Windows) une fois ecoulee. A utiliser '
                                           "pour 'mets un minuteur de X minutes', 'reveille-moi "
                                           "dans X'.",
                            'parameters': {'type': 'object',
                                           'properties': {'seconds': {'type': 'integer',
                                                                      'description': 'Duree totale '
                                                                                     'en secondes '
                                                                                     '(convertir '
                                                                                     'les '
                                                                                     'minutes/heures '
                                                                                     'en '
                                                                                     'secondes)'},
                                                          'label': {'type': 'string',
                                                                    'description': 'Nom optionnel '
                                                                                   'du minuteur, '
                                                                                   "ex: 'pates', "
                                                                                   "'pause'. "
                                                                                   'Laisser vide '
                                                                                   'si '
                                                                                   "l'utilisateur "
                                                                                   'ne donne pas '
                                                                                   'de nom '
                                                                                   'precis.'}},
                                           'required': ['seconds']}}},
 'list_timers': {'type': 'function',
                 'function': {'name': 'list_timers',
                              'description': 'Donne les minuteurs actuellement actifs, leur temps '
                                             'restant et leur heure de sonnerie. A utiliser quand '
                                             "l'utilisateur demande 'quand sonne mon minuteur', "
                                             "'combien de temps reste-t-il', 'quels minuteurs sont "
                                             "actifs'. NE PAS creer de minuteur pour repondre a "
                                             'ces questions.',
                              'parameters': {'type': 'object', 'properties': {}}}},
 'cancel_timer': {'type': 'function',
                  'function': {'name': 'cancel_timer',
                               'description': "Annule un minuteur actif. Avec un 'label', annule "
                                              'celui qui porte ce nom ; sans label, annule tous '
                                              "les minuteurs. A utiliser pour 'annule le "
                                              "minuteur', 'arrete la minuterie', 'desactive le "
                                              "minuteur'.",
                               'parameters': {'type': 'object',
                                              'properties': {'label': {'type': 'string',
                                                                       'description': 'Nom du '
                                                                                      'minuteur a '
                                                                                      'annuler. '
                                                                                      'Vide = '
                                                                                      'tous.'}}}}},
 'play_youtube': {'type': 'function',
                  'function': {'name': 'play_youtube',
                               'description': 'Lance une video ou de la musique sur YouTube. Fait '
                                              'une recherche et clique automatiquement sur le '
                                              'premier resultat. A utiliser TOUJOURS quand '
                                              "l'utilisateur veut regarder ou ecouter quelque "
                                              'chose sur YouTube.',
                               'parameters': {'type': 'object',
                                              'properties': {'query': {'type': 'string',
                                                                       'description': 'Termes de '
                                                                                      'recherche, '
                                                                                      "ex: 'feu de "
                                                                                      "bois damso' "
                                                                                      "ou 'lofi "
                                                                                      "hip hop'"}},
                                              'required': ['query']}}},
 'type_text': {'type': 'function',
               'function': {'name': 'type_text',
                            'description': 'Tape du texte au clavier dans la fenetre active '
                                           '(dictee)',
                            'parameters': {'type': 'object',
                                           'properties': {'text': {'type': 'string',
                                                                   'description': 'Le texte a '
                                                                                  'taper'}},
                                           'required': ['text']}}},
 'press_key': {'type': 'function',
               'function': {'name': 'press_key',
                            'description': 'Appuie sur une touche ou un raccourci (enter, tab, '
                                           'esc, ctrl+s, alt+f4...)',
                            'parameters': {'type': 'object',
                                           'properties': {'key': {'type': 'string',
                                                                  'description': 'Touche ou '
                                                                                 'combinaison, ex: '
                                                                                 'enter, ctrl+s'}},
                                           'required': ['key']}}},
 'click': {'type': 'function',
           'function': {'name': 'click',
                        'description': 'Clique a des coordonnees ecran precises en pixels',
                        'parameters': {'type': 'object',
                                       'properties': {'x': {'type': 'integer'},
                                                      'y': {'type': 'integer'},
                                                      'button': {'type': 'string',
                                                                 'enum': ['left',
                                                                          'right',
                                                                          'middle']}},
                                       'required': ['x', 'y']}}},
 'analyze_screen': {'type': 'function',
                    'function': {'name': 'analyze_screen',
                                 'description': "Capture l'ecran et l'analyse pour repondre a une "
                                                'question (que vois-tu, lis ce texte, ou est tel '
                                                'bouton)',
                                 'parameters': {'type': 'object',
                                                'properties': {'question': {'type': 'string'}},
                                                'required': ['question']}}},
 'read_file': {'type': 'function',
               'function': {'name': 'read_file',
                            'description': "Lit le contenu d'un fichier. Peut lire des lignes "
                                           'precises (start_line/end_line). A privilegier pour '
                                           'lire du code ou du texte avec precision, plutot que '
                                           'analyze_screen.',
                            'parameters': {'type': 'object',
                                           'properties': {'path': {'type': 'string',
                                                                   'description': 'Chemin complet '
                                                                                  'du fichier'},
                                                          'start_line': {'type': 'integer',
                                                                         'description': 'Premiere '
                                                                                        'ligne a '
                                                                                        'lire '
                                                                                        '(optionnel)'},
                                                          'end_line': {'type': 'integer',
                                                                       'description': 'Derniere '
                                                                                      'ligne a '
                                                                                      'lire '
                                                                                      '(optionnel)'}},
                                           'required': ['path']}}},
 'list_files': {'type': 'function',
                'function': {'name': 'list_files',
                             'description': "Liste les fichiers et dossiers d'un repertoire "
                                            'autorise',
                             'parameters': {'type': 'object',
                                            'properties': {'path': {'type': 'string',
                                                                    'description': 'Chemin du '
                                                                                   'dossier '
                                                                                   '(optionnel, '
                                                                                   'defaut: '
                                                                                   'Documents)'}}}}},
 'open_file': {'type': 'function',
               'function': {'name': 'open_file',
                            'description': 'Ouvre un fichier avec son application par defaut '
                                           '(comme un double-clic). A utiliser pour ouvrir un PDF, '
                                           "Word, Excel, image, etc. Utilise d'abord search_files "
                                           'pour trouver le chemin complet, puis open_file pour '
                                           "l'ouvrir.",
                            'parameters': {'type': 'object',
                                           'properties': {'path': {'type': 'string',
                                                                   'description': 'Chemin complet '
                                                                                  'du fichier a '
                                                                                  'ouvrir'}},
                                           'required': ['path']}}},
 'search_files': {'type': 'function',
                  'function': {'name': 'search_files',
                               'description': 'Cherche des fichiers par nom. Retourne les '
                                              'correspondances exactes en premier. Apres avoir '
                                              'trouve le bon fichier, appelle immediatement '
                                              'open_file avec son chemin complet.',
                               'parameters': {'type': 'object',
                                              'properties': {'query': {'type': 'string',
                                                                       'description': 'Nom du '
                                                                                      'fichier '
                                                                                      'cherche, '
                                                                                      'ex: '
                                                                                      "'TD3.pdf'"},
                                                             'folder': {'type': 'string',
                                                                        'description': 'Sous-dossier '
                                                                                       'a '
                                                                                       'privilegier, '
                                                                                       'ex: '
                                                                                       "'Probabilités' "
                                                                                       "ou 'Math'. "
                                                                                       'Optionnel.'}},
                                              'required': ['query']}}},
 'create_file': {'type': 'function',
                 'function': {'name': 'create_file',
                              'description': 'Cree un nouveau fichier avec du contenu (dossiers '
                                             'autorises uniquement)',
                              'parameters': {'type': 'object',
                                             'properties': {'path': {'type': 'string',
                                                                     'description': 'Chemin '
                                                                                    'complet du '
                                                                                    'nouveau '
                                                                                    'fichier'},
                                                            'content': {'type': 'string',
                                                                        'description': 'Contenu du '
                                                                                       'fichier'}},
                                             'required': ['path', 'content']}}},
 'edit_file': {'type': 'function',
               'function': {'name': 'edit_file',
                            'description': "Remplace le contenu d'un fichier existant (dossiers "
                                           'autorises uniquement)',
                            'parameters': {'type': 'object',
                                           'properties': {'path': {'type': 'string',
                                                                   'description': 'Chemin complet '
                                                                                  'du fichier'},
                                                          'content': {'type': 'string',
                                                                      'description': 'Nouveau '
                                                                                     'contenu '
                                                                                     'complet'}},
                                           'required': ['path', 'content']}}},
 'move_mouse': {'type': 'function',
                'function': {'name': 'move_mouse',
                             'description': 'Deplace le curseur de la souris a des coordonnees '
                                            'ecran precises (sans cliquer).',
                             'parameters': {'type': 'object',
                                            'properties': {'x': {'type': 'integer',
                                                                 'description': 'Position '
                                                                                'horizontale en '
                                                                                'pixels'},
                                                           'y': {'type': 'integer',
                                                                 'description': 'Position '
                                                                                'verticale en '
                                                                                'pixels'}},
                                            'required': ['x', 'y']}}},
 'double_click': {'type': 'function',
                  'function': {'name': 'double_click',
                               'description': 'Double-clique a des coordonnees ecran precises en '
                                              'pixels (ex: ouvrir un element).',
                               'parameters': {'type': 'object',
                                              'properties': {'x': {'type': 'integer',
                                                                   'description': 'Position '
                                                                                  'horizontale en '
                                                                                  'pixels'},
                                                             'y': {'type': 'integer',
                                                                   'description': 'Position '
                                                                                  'verticale en '
                                                                                  'pixels'}},
                                              'required': ['x', 'y']}}},
 'scroll': {'type': 'function',
            'function': {'name': 'scroll',
                         'description': 'Fait defiler la fenetre active. Valeur positive = vers le '
                                        'haut, negative = vers le bas.',
                         'parameters': {'type': 'object',
                                        'properties': {'amount': {'type': 'integer',
                                                                  'description': 'Ampleur du '
                                                                                 'defilement, ex: '
                                                                                 '500 (haut) ou '
                                                                                 '-500 (bas)'}},
                                        'required': ['amount']}}},
 'list_windows': {'type': 'function',
                  'function': {'name': 'list_windows',
                               'description': 'Liste les fenetres/applications actuellement '
                                              "ouvertes a l'ecran. Pour 'quelles fenetres sont "
                                              "ouvertes', 'qu'est-ce qui est ouvert'.",
                               'parameters': {'type': 'object', 'properties': {}}}},
 'manage_window': {'type': 'function',
                   'function': {'name': 'manage_window',
                                'description': 'Met une fenetre au premier plan, la reduit ou '
                                               "l'agrandit, en la ciblant par son nom (titre). Ex: "
                                               "'mets Chrome au premier plan', 'reduis Spotify'.",
                                'parameters': {'type': 'object',
                                               'properties': {'action': {'type': 'string',
                                                                         'enum': ['focus',
                                                                                  'minimize',
                                                                                  'maximize'],
                                                                         'description': 'focus = '
                                                                                        'premier '
                                                                                        'plan, '
                                                                                        'minimize '
                                                                                        '= '
                                                                                        'reduire, '
                                                                                        'maximize '
                                                                                        '= '
                                                                                        'agrandir'},
                                                              'name': {'type': 'string',
                                                                       'description': 'Nom/titre '
                                                                                      'de la '
                                                                                      'fenetre, '
                                                                                      'ex: '
                                                                                      "'chrome', "
                                                                                      "'word'"}},
                                               'required': ['action', 'name']}}},
 'media_control': {'type': 'function',
                   'function': {'name': 'media_control',
                                'description': 'Controle la lecture media en cours (Spotify, '
                                               'YouTube, VLC...) : lecture/pause, piste suivante '
                                               'ou precedente, stop.',
                                'parameters': {'type': 'object',
                                               'properties': {'action': {'type': 'string',
                                                                         'enum': ['play_pause',
                                                                                  'next',
                                                                                  'previous',
                                                                                  'stop'],
                                                                         'description': 'play_pause, '
                                                                                        'next '
                                                                                        '(suivant), '
                                                                                        'previous '
                                                                                        '(precedent), '
                                                                                        'stop'}},
                                               'required': ['action']}}},
 'set_volume': {'type': 'function',
                'function': {'name': 'set_volume',
                             'description': 'Monte, baisse ou coupe le volume du systeme. Pour '
                                            "'monte le son', 'baisse le volume', 'coupe le son'.",
                             'parameters': {'type': 'object',
                                            'properties': {'action': {'type': 'string',
                                                                      'enum': ['up',
                                                                               'down',
                                                                               'mute'],
                                                                      'description': 'up (monter), '
                                                                                     'down '
                                                                                     '(baisser), '
                                                                                     'mute '
                                                                                     '(couper/retablir)'},
                                                           'steps': {'type': 'integer',
                                                                     'description': 'Nombre de '
                                                                                    'crans (defaut '
                                                                                    '5). Ignore '
                                                                                    'pour mute.'}},
                                            'required': ['action']}}},
 'read_clipboard': {'type': 'function',
                    'function': {'name': 'read_clipboard',
                                 'description': 'Lit le contenu texte du presse-papier. Pour '
                                                "'qu'est-ce qu'il y a dans le presse-papier', 'lis "
                                                "le presse-papier'.",
                                 'parameters': {'type': 'object', 'properties': {}}}},
 'write_clipboard': {'type': 'function',
                     'function': {'name': 'write_clipboard',
                                  'description': 'Copie un texte dans le presse-papier. Pour '
                                                 "'copie ça', 'mets ce texte dans le "
                                                 "presse-papier'.",
                                  'parameters': {'type': 'object',
                                                 'properties': {'text': {'type': 'string',
                                                                         'description': 'Le texte '
                                                                                        'a '
                                                                                        'copier'}},
                                                 'required': ['text']}}},
 'system_status': {'type': 'function',
                   'function': {'name': 'system_status',
                                'description': "Donne l'etat de la machine : batterie, charge "
                                               "processeur, memoire vive. Pour 'combien de "
                                               "batterie', 'l'ordi rame ?', 'etat du systeme'.",
                                'parameters': {'type': 'object', 'properties': {}}}},
 'remember': {'type': 'function',
              'function': {'name': 'remember',
                           'description': 'Memorise DURABLEMENT un fait ou une preference sur '
                                          "l'utilisateur (survit entre les sessions). Ex: 'retiens "
                                          "que je prefere le the au cafe', 'souviens-toi que mon "
                                          "anniversaire est le 3 mai'.",
                           'parameters': {'type': 'object',
                                          'properties': {'content': {'type': 'string',
                                                                     'description': 'Le '
                                                                                    'fait/preference '
                                                                                    'a retenir, '
                                                                                    'formule '
                                                                                    'clairement'}},
                                          'required': ['content']}}},
 'recall': {'type': 'function',
            'function': {'name': 'recall',
                         'description': "Retrouve ce que Nova a memorise sur l'utilisateur "
                                        "(memoire long terme). Pour 'de quoi tu te souviens', "
                                        "'qu'est-ce que tu sais sur moi'. query optionnel pour "
                                        'filtrer.',
                         'parameters': {'type': 'object',
                                        'properties': {'query': {'type': 'string',
                                                                 'description': 'Mot-cle pour '
                                                                                'filtrer '
                                                                                '(optionnel)'}}}}},
 'forget': {'type': 'function',
            'function': {'name': 'forget',
                         'description': 'Oublie un fait memorise contenant le mot-cle donne. Ex: '
                                        "'oublie ce que tu sais sur mon anniversaire'.",
                         'parameters': {'type': 'object',
                                        'properties': {'query': {'type': 'string',
                                                                 'description': 'Mot-cle '
                                                                                'identifiant le '
                                                                                'fait a oublier'}},
                                        'required': ['query']}}},
 'answer_from_web': {'type': 'function',
                     'function': {'name': 'answer_from_web',
                                  'description': 'Repond a une question factuelle en allant LIRE '
                                                 'le contenu de la meilleure page web (sans ouvrir '
                                                 "de navigateur). A utiliser quand l'utilisateur "
                                                 'veut une REPONSE, pas juste ouvrir des '
                                                 'resultats. Pour ouvrir/naviguer, utiliser '
                                                 'web_search.',
                                  'parameters': {'type': 'object',
                                                 'properties': {'query': {'type': 'string',
                                                                          'description': 'La '
                                                                                         'question '
                                                                                         'ou les '
                                                                                         'mots-cles'}},
                                                 'required': ['query']}}},
 'summarize_document': {'type': 'function',
                        'function': {'name': 'summarize_document',
                                     'description': 'Resume un document local (PDF, Word .docx, '
                                                    ".txt/.md). Utilise search_files d'abord pour "
                                                    'obtenir le chemin complet si besoin.',
                                     'parameters': {'type': 'object',
                                                    'properties': {'path': {'type': 'string',
                                                                            'description': 'Chemin '
                                                                                           'complet '
                                                                                           'du '
                                                                                           'document'}},
                                                    'required': ['path']}}},
 'read_screen_text': {'type': 'function',
                      'function': {'name': 'read_screen_text',
                                   'description': "Lit le TEXTE affiche a l'ecran (fenetre active) "
                                                  "par OCR, plus fiable qu'analyze_screen pour du "
                                                  'texte. Peut le copier dans le presse-papier.',
                                   'parameters': {'type': 'object',
                                                  'properties': {'copy': {'type': 'boolean',
                                                                          'description': 'true '
                                                                                         'pour '
                                                                                         'copier '
                                                                                         'le texte '
                                                                                         'lu dans '
                                                                                         'le '
                                                                                         'presse-papier'}}}}},
 'power_action': {'type': 'function',
                  'function': {'name': 'power_action',
                               'description': 'Verrouille, met en veille, eteint ou redemarre le '
                                              'PC. Les actions eteindre/redemarrer/veille '
                                              'demandent confirmation.',
                               'parameters': {'type': 'object',
                                              'properties': {'action': {'type': 'string',
                                                                        'enum': ['lock',
                                                                                 'sleep',
                                                                                 'shutdown',
                                                                                 'restart'],
                                                                        'description': 'lock '
                                                                                       '(verrouiller), '
                                                                                       'sleep '
                                                                                       '(veille), '
                                                                                       'shutdown '
                                                                                       '(eteindre), '
                                                                                       'restart '
                                                                                       '(redemarrer)'}},
                                              'required': ['action']}}},
 'screen_brightness': {'type': 'function',
                       'function': {'name': 'screen_brightness',
                                    'description': "Regle la luminosite de l'ecran. Donne soit un "
                                                   'niveau (0-100), soit une action '
                                                   'monter/baisser.',
                                    'parameters': {'type': 'object',
                                                   'properties': {'level': {'type': 'integer',
                                                                            'description': 'Niveau '
                                                                                           'cible '
                                                                                           '0-100 '
                                                                                           '(optionnel)'},
                                                                  'action': {'type': 'string',
                                                                             'enum': ['up', 'down'],
                                                                             'description': 'up '
                                                                                            '(monter) '
                                                                                            'ou '
                                                                                            'down '
                                                                                            '(baisser) '
                                                                                            'par '
                                                                                            'pas '
                                                                                            '(optionnel)'}}}}},
 'add_todo': {'type': 'function',
              'function': {'name': 'add_todo',
                           'description': 'Ajoute une tache a la liste de choses a faire '
                                          "(persistante). Ex: 'ajoute acheter du pain a ma liste'.",
                           'parameters': {'type': 'object',
                                          'properties': {'task': {'type': 'string',
                                                                  'description': 'La tache a '
                                                                                 'ajouter'}},
                                          'required': ['task']}}},
 'list_todos': {'type': 'function',
                'function': {'name': 'list_todos',
                             'description': "Enumere les taches a faire. Pour 'qu'est-ce que j'ai "
                                            "a faire', 'ma liste de taches'.",
                             'parameters': {'type': 'object', 'properties': {}}}},
 'done_todo': {'type': 'function',
               'function': {'name': 'done_todo',
                            'description': 'Marque une tache comme faite (par numero ou par '
                                           'mot-cle) et la retire de la liste.',
                            'parameters': {'type': 'object',
                                           'properties': {'task': {'type': 'string',
                                                                   'description': 'Numero (1,2..) '
                                                                                  'ou mot-cle de '
                                                                                  'la tache '
                                                                                  'faite'}},
                                           'required': ['task']}}},
 'set_alarm': {'type': 'function',
               'function': {'name': 'set_alarm',
                            'description': "Programme une alarme a une HEURE FIXE (ex: '7h30', "
                                           "'14:00'). Differt des minuteurs relatifs (set_timer). "
                                           "Si l'heure est passee, c'est pour le lendemain.",
                            'parameters': {'type': 'object',
                                           'properties': {'time': {'type': 'string',
                                                                   'description': 'Heure, ex: '
                                                                                  "'7h30' ou "
                                                                                  "'14:00'"},
                                                          'label': {'type': 'string',
                                                                    'description': 'Intitule '
                                                                                   'optionnel, ex: '
                                                                                   "'reunion'"}},
                                           'required': ['time']}}}}

# --- Fonctions d'implementation (copiees a l'identique) ---
def _open_url(url: str, browser: str = "") -> str:
    """Ouvre une URL, dans le navigateur par defaut ou dans un navigateur precis."""
    if not url:
        return "No address given."
    u = url.strip()
    if not u.startswith(("http://", "https://")):
        u = "https://" + u

    # Navigateur precis demande (ex: "sur Opera GX") -> on lance l'exe avec l'URL
    if browser:
        from core.tools import apps
        key = browser.strip().lower()
        entry = apps.KNOWN_APPS.get(key)
        try:
            import subprocess, shutil, os
            if entry and entry[0] == "cmd" and shutil.which(entry[1]):
                subprocess.Popen(f'{entry[1]} "{u}"', shell=True)
                return f"Opened {url} in {browser}."
            if entry and entry[0] == "path":
                for cand in entry[1]:
                    exe = os.path.expandvars(cand).split(" --")[0].strip().strip('"')
                    if os.path.exists(exe):
                        subprocess.Popen(f'"{exe}" "{u}"', shell=True)
                        return f"Opened {url} in {browser}."
            # Repli : start "" <navigateur> <url> (le shell resout le navigateur par nom)
            subprocess.Popen(f'start "" "{key}" "{u}"', shell=True)
            return f"Opened {url} in {browser}."
        except Exception as e:
            return f"I couldn't open {url} in {browser}: {e}"

    # Navigateur par defaut
    try:
        webbrowser.open(u)
        return f"Opened {url} in the browser."
    except Exception as e:
        return f"Error opening {url}: {e}"

def _web_search(query: str, site: str = "") -> str:
    """Ouvre la page de resultats (pour naviguer) ET renvoie un resume des premiers
    resultats, que le LLM pourra restituer a l'oral."""
    if not query:
        return "No search given."
    import urllib.parse
    full_query = query
    # Ciblage d'un site precis via l'operateur site: de Google
    if site:
        s = site.strip().lower()
        domains = {
            "wikipedia": "fr.wikipedia.org", "youtube": "youtube.com",
            "github": "github.com", "stackoverflow": "stackoverflow.com",
            "reddit": "reddit.com", "amazon": "amazon.fr",
        }
        domain = domains.get(s, s if "." in s else f"{s}.com")
        full_query = f"{query} site:{domain}"
    q = urllib.parse.quote(full_query)

    # 1. Ouvre le navigateur : l'utilisateur veut souvent naviguer les pages ensuite.
    opened = False
    try:
        webbrowser.open(f"https://www.google.com/search?q={q}")
        opened = True
    except Exception as e:
        log.info(f"[SEARCH] Ouverture navigateur echouee : {e}")

    # 2. Recupere un resume des resultats (best-effort) a restituer a l'oral.
    resume = _fetch_search_snippets(full_query)
    cible = f" on {site}" if site else ""
    entete = (f"Opened the search{cible} for {query}." if opened
              else f"Recherche{cible} pour : {query}.")
    if resume:
        return (entete + " Premiers resultats (a resumer brievement a l'oral, "
                "sans lire les liens) :\n" + resume)
    return entete

def _fetch_search_snippets(query: str, max_results: int = 5) -> str:
    """Recupere quelques titres + extraits des resultats (DuckDuckGo HTML, sans cle API).
    Best-effort : renvoie "" si indisponible. Sert au resume oral, pas a la navigation."""
    import requests as _req
    import re, html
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
            return ""
        titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', r.text, re.DOTALL)
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.DOTALL)

        def _clean(s):
            return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()

        out = []
        for i in range(min(max_results, len(titles))):
            titre = _clean(titles[i])
            extrait = _clean(snippets[i]) if i < len(snippets) else ""
            if titre:
                out.append(f"- {titre}" + (f" : {extrait}" if extrait else ""))
        return "\n".join(out)
    except Exception:
        return ""

def _notes_dir():
    """Renvoie (et cree) le dossier des notes : Documents/Notes Nova."""
    import os
    candidates = [
        os.path.expanduser("~/OneDrive/Documents"),
        os.path.expanduser("~/Documents"),
    ]
    base = next((d for d in candidates if os.path.isdir(d)), os.path.expanduser("~"))
    folder = os.path.join(base, "Notes Nova")
    os.makedirs(folder, exist_ok=True)
    return folder

def _safe_filename(name: str) -> str:
    """Transforme un nom de note en nom de fichier valide."""
    import re
    n = name.strip()
    n = re.sub(r'[<>:"/\\|?*]', "", n)   # caracteres interdits Windows
    n = re.sub(r"\s+", " ", n).strip()
    return n[:80] if n else ""

def _find_note(name: str):
    """Renvoie le chemin du fichier note correspondant au nom (insensible a la casse), ou None."""
    import os
    folder = _notes_dir()
    target = _safe_filename(name).lower()
    if not target:
        return None
    for f in os.listdir(folder):
        if f.lower().endswith(".md") and f[:-3].lower() == target:
            return os.path.join(folder, f)
    return None

def _create_note(name: str, content: str = "") -> str:
    """Cree une NOUVELLE note nommee. Refuse si le nom existe deja."""
    import os
    from datetime import datetime
    clean = _safe_filename(name)
    if not clean:
        return "I need a name for the note. What should I call it?"
    if _find_note(clean):
        return f"A note called '{clean}' already exists. Pick another name, or tell me to add to it."
    path = os.path.join(_notes_dir(), clean + ".md")
    stamp = datetime.now().strftime("%d/%m/%Y at %H:%M")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"# {clean}\n\n_Créée le {stamp}_\n\n")
            if content.strip():
                f.write(f"- {content.strip()}\n")
        return f"Note '{clean}' created." + (" I added what you said to it." if content.strip() else "")
    except Exception as e:
        return f"I couldn't create the note: {e}"

def _add_to_note(name: str, content: str) -> str:
    """Ajoute une ligne a une note existante, identifiee par son nom exact."""
    clean = _safe_filename(name)
    path = _find_note(clean)
    if not path:
        return f"I can't find a note called '{clean}'. Want me to create it?"
    if not content or not content.strip():
        return "What should I add to the note?"
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"- {content.strip()}\n")
        return f"Added to the note '{clean}'."
    except Exception as e:
        return f"I couldn't edit the note: {e}"

def _list_notes() -> str:
    """Liste les notes existantes par leur nom."""
    import os
    folder = _notes_dir()
    noms = [f[:-3] for f in sorted(os.listdir(folder)) if f.lower().endswith(".md")]
    if not noms:
        return "You have no notes yet."
    if len(noms) == 1:
        return f"You have one note: '{noms[0]}'."
    return "Tes notes : " + ", ".join(f"« {n} »" for n in noms) + "."

def _read_note(name: str) -> str:
    """Lit le contenu d'une note (les lignes ajoutees)."""
    clean = _safe_filename(name)
    path = _find_note(clean)
    if not path:
        return f"I can't find a note called '{clean}'."
    try:
        lignes = []
        with open(path, encoding="utf-8") as f:
            for l in f:
                l = l.strip()
                if l.startswith("- "):
                    lignes.append(l[2:])
        if not lignes:
            return f"The note '{clean}' is empty."
        return f"Note « {clean} » : " + " ; ".join(lignes) + "."
    except Exception as e:
        return f"I couldn't read the note: {e}"

def _clean_label(label: str) -> str:
    """Renvoie un nom de minuteur utile, ou '' si le libelle est generique."""
    lab = (label or "").strip()
    return "" if lab.lower() in _GENERIC_LABELS else lab

def _format_heure_orale(dt) -> str:
    """Heure prete a etre DITE, en anglais : '6:22 PM' -> « six twenty-two PM ».

    Sur douze heures avec AM/PM : c'est ainsi qu'un anglophone dit l'heure. La
    version francaise (« 18 heures 22 ») transposee telle quelle donnait
    « 18 hours 22 », que personne ne dit.
    """
    h, m = dt.hour, dt.minute
    suffixe = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    if m == 0:
        return f"{h12} {suffixe}"
    # « oh » sous 10 minutes : « 9 oh 5 PM », comme a l'oral.
    return f"{h12} {m} {suffixe}" if m >= 10 else f"{h12} oh {m} {suffixe}"

def _format_duree(seconds: int) -> str:
    if seconds >= 3600:
        h, m = seconds // 3600, (seconds % 3600) // 60
        return f"{h} hour" + ("s" if h > 1 else "") + (f" and {m} minutes" if m else "")
    if seconds >= 60:
        m, s = seconds // 60, seconds % 60
        return f"{m} minute" + ("s" if m > 1 else "") + (f" and {s} seconds" if s else "")
    return f"{seconds} seconds"

def _notify_windows(title: str, message: str):
    """Notification Windows (toast) + sonnerie audible. Sans dependance."""
    # Sonnerie : winsound.Beep genere une VRAIE tonalite (contrairement a
    # MessageBeep qui depend du theme sonore et reste souvent muet).
    try:
        import winsound
        for _ in range(3):
            winsound.Beep(880, 250)   # La aigu, 250 ms
            winsound.Beep(660, 250)   # Mi
    except Exception:
        pass
    try:
        import os
        import subprocess
        # Titre et message passent par l'ENVIRONNEMENT, jamais dans le script :
        # l'apostrophe de « Time's up! » fermait la chaine et PowerShell rejetait
        # tout, donc aucun minuteur n'affichait rien. Ferme aussi l'injection.
        ps = (
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null;"
            "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
            "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
            "$t.GetElementsByTagName('text').Item(0).AppendChild($t.CreateTextNode($env:NOVA_TITRE))|Out-Null;"
            "$t.GetElementsByTagName('text').Item(1).AppendChild($t.CreateTextNode($env:NOVA_MESSAGE))|Out-Null;"
            "$n=[Windows.UI.Notifications.ToastNotification]::new($t);"
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Nova').Show($n);"
        )
        subprocess.Popen(["powershell", "-NoProfile", "-Command", ps],
                         env=dict(os.environ, NOVA_TITRE=title, NOVA_MESSAGE=message),
                         creationflags=0x08000000)  # CREATE_NO_WINDOW
    except Exception:
        pass

def _set_timer(seconds, label: str = "") -> str:
    """Lance une minuterie non bloquante ; annonce l'heure de sonnerie."""
    import threading, time
    from datetime import datetime, timedelta
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return "Invalid timer duration."
    if seconds <= 0:
        return "The duration has to be positive."

    nom = _clean_label(label)
    tid = _TIMER_ID[0]; _TIMER_ID[0] += 1
    end = time.time() + seconds

    def _fire():
        titre = f"Minuteur : {nom}" if nom else "Timer finished"
        _notify_windows(titre, "Time's up!")
        _ACTIVE_TIMERS.pop(tid, None)

    t = threading.Timer(seconds, _fire)
    t.daemon = True
    _ACTIVE_TIMERS[tid] = {"timer": t, "label": nom, "end": end}
    t.start()

    heure = _format_heure_orale(datetime.fromtimestamp(end))
    cible = f" pour {nom}" if nom else ""
    return f"Timer{cible} set for {_format_duree(seconds)}. It'll go off at {heure}."

def _list_timers() -> str:
    """Liste les minuteurs actifs avec le temps restant."""
    import time
    from datetime import datetime
    actifs = {k: v for k, v in _ACTIVE_TIMERS.items() if v["end"] > time.time()}
    if not actifs:
        return "Il n'y a aucun minuteur actif."
    parts = []
    for info in actifs.values():
        restant = int(info["end"] - time.time())
        heure = _format_heure_orale(datetime.fromtimestamp(info["end"]))
        lbl = f" {info['label']}" if info["label"] else ""
        parts.append(f"timer{lbl}: {_format_duree(restant)} left, ringing at {heure}")
    if len(parts) == 1:
        return "Il y a un " + parts[0] + "."
    return f"Il y a {len(parts)} minuteurs. " + " ; ".join(parts) + "."

def _cancel_timer(label: str = "") -> str:
    """Annule un minuteur par son nom, ou tous si aucun nom n'est donne."""
    import time
    actifs = {k: v for k, v in _ACTIVE_TIMERS.items() if v["end"] > time.time()}
    if not actifs:
        return "There's no timer to cancel."
    nom = _clean_label(label)
    if nom:
        cibles = {k: v for k, v in actifs.items() if nom.lower() in v["label"].lower()}
        if not cibles:
            return f"I can't find a timer called {nom}."
    else:
        cibles = actifs  # aucun nom -> on annule tout
    for k, v in cibles.items():
        v["timer"].cancel()
        _ACTIVE_TIMERS.pop(k, None)
    if len(cibles) == 1:
        return "Timer cancelled."
    return f"{len(cibles)} timers cancelled."

def _set_alarm(time_str: str, label: str = "") -> str:
    """Programme une alarme a une HEURE FIXE (ex: '7h30', '14:00'). Sonne + notif.
    Si l'heure est deja passee aujourd'hui, l'alarme est mise pour le lendemain."""
    import re
    import threading
    from datetime import datetime, timedelta
    if not time_str:
        return "What time do you want the alarm?"
    m = re.search(r"(\d{1,2})\s*[:h]\s*(\d{2})?", str(time_str))
    if not m:
        return "I didn't catch the time. Say it like 7:30 or 14:00."
    h = int(m.group(1))
    mn = int(m.group(2) or 0)
    if not (0 <= h < 24 and 0 <= mn < 60):
        return "That time isn't valid."
    now = datetime.now()
    cible = now.replace(hour=h, minute=mn, second=0, microsecond=0)
    if cible <= now:
        cible += timedelta(days=1)
    nom = _clean_label(label)

    def _ring():
        titre = "Alarme" + (f" — {nom}" if nom else "")
        _notify_windows(titre, (nom or "Alarme") + " !")

    t = threading.Timer((cible - now).total_seconds(), _ring)
    t.daemon = True
    t.start()
    _ALARM_ID[0] += 1
    _ACTIVE_ALARMS[_ALARM_ID[0]] = {"timer": t, "label": nom, "at": cible}
    cible_txt = f" ({nom})" if nom else ""
    return f"Alarm{cible_txt} set for {_format_heure_orale(cible)}."

def _get_weather(city: str = "") -> str:
    """Recupere la meteo actuelle via wttr.in (gratuit, sans cle API)."""
    import requests as _req
    try:
        loc = city.strip() if city else "Paris"
        # wttr.in retourne la meteo en JSON propre, sans HTML.
        # Pas de lang=fr : la phrase est dite par une voix ANGLAISE. Avec lang=fr,
        # seul le ciel arrivait en francais (« Sky: Ensoleillé ») au milieu d'une
        # phrase anglaise, et la voix l'ecorchait.
        url = f"https://wttr.in/{_req.utils.quote(loc)}?format=j1"
        r = _req.get(url, timeout=8,
                     headers={"User-Agent": "Nova-Assistant/1.0"})
        r.raise_for_status()
        data = r.json()
        current = data["current_condition"][0]
        temp = current["temp_C"]
        feels = current["FeelsLikeC"]
        desc = current.get("weatherDesc", [{}])[0].get("value", "unknown").strip()
        humidity = current["humidity"]
        wind = current["windspeedKmph"]

        # Prevision du jour
        day = data["weather"][0]
        tmax = day["maxtempC"]
        tmin = day["mintempC"]

        phrase = (
            f"In {loc} it's currently {temp} degrees, feels like {feels}. "
            f"Sky: {desc}. Humidity {humidity} percent, wind {wind} kilometres an hour. "
            f"Today: {tmin} tonight, {tmax} during the day."
        )
        # Demain : wttr.in le fournit deja dans la meme reponse. Sans lui,
        # « et demain ? » partait en recherche web, qui ne trouvait rien.
        if len(data["weather"]) > 1:
            demain = data["weather"][1]
            horaires = demain.get("hourly") or []
            # Le ciel de midi (creneau 12h00 sur 8 creneaux de 3 h).
            ciel = (horaires[4] if len(horaires) > 4 else {}).get(
                "weatherDesc", [{}])[0].get("value", "").strip()
            phrase += (f" Tomorrow: {demain['mintempC']} to {demain['maxtempC']} degrees"
                       + (f", {ciel.lower()} at midday." if ciel else "."))
        return phrase
    except Exception as e:
        return f"I couldn't fetch the weather for {city or 'your city'}: {e}"

def _get_datetime() -> str:
    """Retourne la date et l'heure actuelles du systeme."""
    from datetime import datetime
    now = datetime.now()
    jours = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
    mois = ["January","February","March","April","May","June",
            "July","August","September","October","November","December"]
    # Meme formateur que les alarmes : une seule facon de dire l'heure.
    heure_txt = _format_heure_orale(now)
    return (f"It is {heure_txt}. Today is "
            f"{jours[now.weekday()]}, {mois[now.month-1]} {now.day}, {now.year}.")

def _play_youtube(query: str) -> str:
    """Lance une video YouTube en parsant les resultats pour obtenir l'URL directe."""
    import urllib.parse, re, json
    if not query:
        return "No search given."
    q = urllib.parse.quote_plus(query)
    search_url = f"https://www.youtube.com/results?search_query={q}"
    import requests as _req
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/124.0.0.0 Safari/537.36"),
        "Accept-Language": "fr-FR,fr;q=0.9",
    }
    try:
        r = _req.get(search_url, headers=headers, timeout=10)
    except Exception:
        webbrowser.open(search_url)
        return f"Opened the YouTube search for {query}."

    video_id = None
    if r.status_code == 200:
        m = re.search(r"var ytInitialData\s*=\s*(\{.+?\});</script>", r.text)
        if m:
            try:
                data = json.loads(m.group(1))
                contents = (data["contents"]["twoColumnSearchResultsRenderer"]
                            ["primaryContents"]["sectionListRenderer"]
                            ["contents"][0]["itemSectionRenderer"]["contents"])
                for item in contents:
                    vid = item.get("videoRenderer", {}).get("videoId")
                    if vid:
                        video_id = vid
                        break
            except Exception:
                pass
        if not video_id:
            ids = re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', r.text)
            if ids:
                video_id = ids[0]

    if video_id:
        webbrowser.open(f"https://www.youtube.com/watch?v={video_id}")
        return f"Playing the YouTube video for {query}."
    else:
        webbrowser.open(search_url)
        return f"Opened the YouTube search for {query}."
