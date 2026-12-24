# Backend vision : réglages conseillés

Conseils pour décrire des photos avec un **serveur MCP de vision** (`vision_backend: mcp`). Ce ne sont
pas des valeurs imposées : tous ces réglages sont dans l'onglet Whoosh Memory, section du modèle de
vision.

## Outil et arguments

Deux façons de procéder, selon les outils du serveur (le bouton de liste des outils MCP ou
`whoosh_vision_mcp_list(server=…)` les montre) :

- **Réponse JSON suivant le schéma** (conseillé quand l'outil l'accepte). Exemple : un outil
  `analyze_image_json` avec un argument de schéma.
  - `vision_mcp_tool` : `analyze_image_json` ;
  - `vision_mcp_schema_arg` : le nom de l'argument qui reçoit le schéma JSON de la collection
    (souvent `schema`). Le plugin y envoie le schéma des champs à remplir.
  - Consigne de la collection en mode « Ajoutée » (`prompt_mode: complete`).
- **Légende en texte libre**. Exemple : un outil `caption_image` avec `length` et `language`.
  - `vision_mcp_tool` : `caption_image` ;
  - `vision_mcp_extra_args` : `{"length": "index", "language": "en"}` ;
  - consigne en mode « Seule » (`prompt_mode: replace`) : la légende va dans le champ
    « description… », les autres champs restent vides. Les champs obligatoires ne sont alors pas
    exigés.
  - Légendes en anglais, recherches en français : cocher « Chercher aussi en anglais »
    (`query_bridge: fr-en`) sur la collection.

## Charge et délais

- Le plugin envoie **une seule image à la fois** au serveur MCP. Un petit serveur sur un CPU
  modeste (VM gratuite, Raspberry Pi) ne gagne rien à recevoir plusieurs images en parallèle.
- `vision_timeout` : prévoir large pour un modèle local sur CPU, par exemple **660 s**. Une image
  qui dépasse le délai est comptée en erreur et réessayée au passage suivant.
- `photos_batch_size` limite le nombre d'images décrites par passage. Pour un grand dossier, une
  tâche planifiée qui relance l'indexation toutes les heures avance par lots.
- Une collection peut avoir **son propre outil** (`vision_tool`) sur le serveur des réglages, par
  exemple `analyze_animation_json` pour une collection de vidéos (`media: videos`) à côté de
  `analyze_image_json` pour les photos.

## Contrat du schéma

Chaque réponse est validée avant d'être indexée (SPEC v0.17, phase E) :

- une valeur hors de la liste d'un choix devient « indéterminé » si la liste a cette valeur. La
  fiche compte comme **corrigée**, et la valeur inconnue apparaît dans le rapport de qualité (bouton
  « Aperçu » de la collection), qui propose de l'ajouter aux choix ;
- une réponse inexploitable, ou sans un champ obligatoire, n'est pas indexée. La photo est
  réessayée au passage suivant, **3 fois** au plus, puis **écartée** jusqu'à un changement de
  schéma ou de consigne, ou jusqu'à un clic sur « Redécrire ».

## Savoir quelles photos redécrire

- `described_by` garde le modèle qui a décrit chaque photo (affiché dans l'aperçu).
- L'empreinte de description (schéma + mode et texte de la consigne) est enregistrée pour chaque
  photo. Si le schéma ou la consigne change, le rapport de qualité compte les photos décrites avec
  l'ancienne version (« dérive ») : elles sont redécrites au passage suivant.
- Un changement de modèle seul ne redécrit pas les photos déjà décrites : leurs descriptions
  restent en cache (même « Tout reconstruire » les réutilise). Pour tout redécrire avec un nouveau
  modèle, modifier la consigne de la collection, ou « Redécrire » photo par photo.
