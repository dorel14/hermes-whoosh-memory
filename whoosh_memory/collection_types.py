"""Types de collections : champs de base (fixes) et schémas par défaut (modifiables).

Chaque type garde ses champs de base, utilisés par le plugin (dédoublonnage, fraîcheur, texte
indexé) ; l'utilisateur ajoute ses propres champs à côté, au format de :mod:`photo_schema`.
Les schémas par défaut sont proposés à la création d'une collection, dans la langue de
l'interface (français, sinon anglais), et restent modifiables.

Qui remplit les champs ajoutés :

- ``photos`` : le modèle de vision ;
- ``files`` (documents) : les métadonnées du fichier (frontmatter YAML, propriétés PDF ou
  .docx), voir :func:`metadata_values` ;
- ``veille`` : l'agent, avec ``whoosh_veille_add(fields=…)`` ;
- ``records`` (fiches) : l'agent, avec ``whoosh_collection_add(fields=…)``.
"""

from __future__ import annotations

import copy
from typing import Any

from .photo_schema import PhotoField, fold, validate_values

__all__ = ["KINDS", "base_fields", "default_schema", "reserved_names", "types",
           "metadata_values"]

KINDS = ("files", "photos", "veille", "records")

# (nom, type, rôle) ; le rôle est traduit par l'interface (i18n).
_BASE: dict[str, tuple[tuple[str, str, str], ...]] = {
    "files": (
        ("path", "texte", "Chemin du fichier (ou clé d'une note)."),
        ("title", "texte", "Nom du fichier, ou titre de la note."),
        ("content", "texte", "Texte extrait, découpé en morceaux."),
        ("tags", "mots-clés", "Tags d'une note déposée par l'agent."),
    ),
    "photos": (
        ("path", "texte", "Chemin de l'image."),
        ("filename", "texte", "Nom du fichier, cherchable."),
        ("taken_at", "date", "Date de modification du fichier."),
    ),
    "records": (
        ("title", "texte", "Titre de la fiche."),
        ("content", "texte", "Texte libre (facultatif)."),
        ("tags", "mots-clés", "Tags libres (facultatif)."),
        ("path", "texte", "Clé stable : renvoyer la même clé remplace la fiche."),
    ),
}

#: Noms interdits dans un schéma, par type (en plus de photo_schema.RESERVED).
_RESERVED_EXTRA = {
    "veille": {"url", "source", "summary", "key_points", "topics", "published_at", "first_seen",
               "last_seen", "seen_count", "collected_by", "lang", "extra"},
    "records": {"path"},
    "files": {"path"},
}

_DEFAULTS: dict[str, dict[str, list[dict[str, Any]]]] = {
    # Photos : rien qui pousse le modèle à deviner (ambiance, émotions) ; des listes de choix
    # utiles à la recherche, chacune avec « indéterminé » quand ce n'est pas visible.
    "photos": {
        "fr": [
            {"name": "description", "type": "text",
             "description": "Ce qui est visible sur la photo, en une ou deux phrases, sans "
             "supposer ce qu'on ne voit pas."},
            {"name": "lieu", "type": "text",
             "description": "Type de lieu visible (cuisine, plage, rue…) ; vide si on ne le "
             "voit pas."},
            {"name": "interieur_exterieur", "type": "choice",
             "values": ["intérieur", "extérieur", "indéterminé"]},
            {"name": "cadrage", "type": "choice",
             "values": ["visage", "buste", "mi-corps", "en pied", "plan large", "indéterminé"],
             "description": "Cadrage de la personne principale ; plan large s'il n'y a personne "
             "au premier plan."},
            {"name": "niveau", "type": "choice",
             "values": ["commun", "suggestif", "sensuel", "nsfw", "indéterminé"],
             "description": "Niveau du contenu, pour filtrer : commun s'il n'a rien de "
             "suggestif."},
            {"name": "cheveux", "type": "choice",
             "values": ["blonds", "châtains", "bruns", "noirs", "roux", "gris ou blancs",
                        "colorés", "indéterminé"],
             "description": "Couleur des cheveux de la personne principale ; indéterminé s'il "
             "n'y a personne ou si on ne les voit pas."},
            {"name": "mots_cles", "type": "keywords",
             "description": "Objets, couleurs et éléments visibles."},
        ],
        "en": [
            {"name": "description", "type": "text",
             "description": "What is visible in the photo, in one or two sentences, without "
             "assuming what cannot be seen."},
            {"name": "place", "type": "text",
             "description": "Kind of place visible (kitchen, beach, street…); empty if it "
             "cannot be seen."},
            {"name": "indoor_outdoor", "type": "choice",
             "values": ["indoor", "outdoor", "undetermined"]},
            {"name": "framing", "type": "choice",
             "values": ["face", "head and shoulders", "waist up", "full body", "wide shot",
                        "undetermined"],
             "description": "Framing of the main person; wide shot when nobody is in the "
             "foreground."},
            {"name": "level", "type": "choice",
             "values": ["common", "suggestive", "sensual", "nsfw", "undetermined"],
             "description": "Content level, for filtering: common when nothing is suggestive."},
            {"name": "hair", "type": "choice",
             "values": ["blond", "light brown", "brown", "black", "red", "grey or white",
                        "dyed", "undetermined"],
             "description": "Hair colour of the main person; undetermined if there is nobody or "
             "it cannot be seen."},
            {"name": "keywords", "type": "keywords",
             "description": "Objects, colours and visible elements."},
        ],
    },
    "files": {
        "fr": [
            {"name": "auteur", "type": "text", "description": "Auteur du document."},
            {"name": "date_document", "type": "date", "description": "Date du document."},
            {"name": "mots_cles", "type": "keywords", "description": "Mots-clés du document."},
        ],
        "en": [
            {"name": "author", "type": "text", "description": "Author of the document."},
            {"name": "document_date", "type": "date", "description": "Date of the document."},
            {"name": "keywords", "type": "keywords", "description": "Keywords of the document."},
        ],
    },
    "veille": {
        "fr": [
            {"name": "type_source", "type": "choice",
             "values": ["article", "vidéo", "publication", "dépôt de code", "annonce", "autre"],
             "description": "Nature de la source."},
            {"name": "pertinence", "type": "choice", "values": ["haute", "moyenne", "basse"],
             "description": "Intérêt pour le sujet suivi."},
        ],
        "en": [
            {"name": "source_type", "type": "choice",
             "values": ["article", "video", "paper", "code repository", "announcement", "other"],
             "description": "Kind of source."},
            {"name": "relevance", "type": "choice", "values": ["high", "medium", "low"],
             "description": "Interest for the topic followed."},
        ],
    },
    "records": {
        "fr": [
            {"name": "categorie", "type": "text", "description": "Catégorie de la fiche."},
            {"name": "statut", "type": "choice", "values": ["à faire", "en cours", "fait"]},
            {"name": "date", "type": "date", "description": "Date utile (échéance, événement)."},
            {"name": "mots_cles", "type": "keywords"},
        ],
        "en": [
            {"name": "category", "type": "text", "description": "Category of the entry."},
            {"name": "status", "type": "choice", "values": ["to do", "in progress", "done"]},
            {"name": "date", "type": "date", "description": "Useful date (deadline, event)."},
            {"name": "keywords", "type": "keywords"},
        ],
    },
}

# Documents : noms de métadonnées reconnus pour un champ, par groupe (comparés sans accents).
_METADATA_GROUPS = (
    {"author", "authors", "auteur", "auteurs", "creator", "createur", "autor"},
    {"date", "document_date", "date_document", "created", "creation_date", "creationdate",
     "date_creation", "published", "publication_date"},
    {"keywords", "mots_cles", "motscles", "tags", "keyword"},
    {"subject", "sujet", "description", "resume", "summary"},
    {"category", "categorie", "categories", "type"},
    {"lang", "language", "langue"},
    {"modified", "moddate", "last_modified", "date_modification"},
)


def _lang(lang: str) -> str:
    return "fr" if str(lang or "").lower().startswith("fr") else "en"


def base_fields(kind: str) -> list[dict[str, str]]:
    """Champs de base d'un type : ``[{name, type, description}]`` (non traduits)."""
    if kind == "veille":
        from .veille_index import RECORD_FIELDS

        return [{"name": n, "type": t, "description": d} for n, t, _by, d in RECORD_FIELDS]
    return [{"name": n, "type": t, "description": d} for n, t, d in _BASE.get(kind, ())]


def reserved_names(kind: str) -> set[str]:
    return set(_RESERVED_EXTRA.get(kind, set()))


def default_schema(kind: str, lang: str = "fr") -> dict[str, Any]:
    """Schéma proposé pour un type, forme explicite ``{"fields": [...]}``."""
    return {"fields": copy.deepcopy(_DEFAULTS.get(kind, {}).get(_lang(lang), []))}


def types(lang: str = "fr") -> list[dict[str, Any]]:
    """Description des types pour l'agent et l'interface."""
    filled_by = {
        "files": "metadata", "photos": "vision", "veille": "agent", "records": "agent",
    }
    return [
        {"kind": k, "filled_by": filled_by[k], "base_fields": base_fields(k),
         "default_schema": default_schema(k, lang)}
        for k in KINDS
    ]


def _candidates(name: str) -> list[str]:
    key = fold(name).replace(" ", "_")
    out = [key]
    for group in _METADATA_GROUPS:
        if key in group:
            out += sorted(group - {key})
    return out


def metadata_values(metadata: dict[str, Any], fields: list[PhotoField]) -> dict[str, Any]:
    """Métadonnées d'un document → valeurs typées des champs (nom du champ, puis alias)."""
    if not metadata or not fields:
        return {}
    folded = {fold(str(k)).replace(" ", "_").replace("-", "_"): v for k, v in metadata.items()}
    raw: dict[str, Any] = {}
    for f in fields:
        for key in _candidates(f.name):
            value = folded.get(key)
            if value not in (None, "", []):
                raw[f.name] = value
                break
    if not raw:
        return {}
    values, _errors = validate_values(raw, fields)  # valeur illisible : champ laissé vide
    return {k: v for k, v in values.items() if k in raw}
