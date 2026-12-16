"""Modèles de schéma : galerie fournie par le plugin et modèles enregistrés par l'utilisateur.

Un modèle = un type de collection (``kind``), un titre, une description, un schéma de champs
(format de :mod:`photo_schema`) et, pour les photos, une consigne pour le modèle de vision.

- **Galerie** : quelques modèles prêts à l'emploi, en français et en anglais (identifiant
  ``builtin:<nom>``), en plus du schéma proposé pour chaque type (:mod:`collection_types`).
- **Modèles enregistrés** : propres à l'agent (profil) actif, dans
  ``<profil>/whoosh-memory/templates.json``. Gérer les collections d'un profil ne donne pas le
  droit de fournir des modèles aux autres profils.
- **Modèles partagés** (sur option, ``templates_shared``) : en plus, un fichier commun à tous les
  profils, ``<racine Hermes>/whoosh-memory/shared-templates.json`` (racine donnée par
  ``hermes_constants.get_default_hermes_root``) ; identifiants ``shared:<nom>``. Désactivé, ce
  fichier n'est ni lu ni écrit.

Un modèle enregistré est une copie : le modifier ne change pas les collections déjà créées.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from . import collection_types
from .photo_schema import SchemaError, fold, normalize_schema

logger = logging.getLogger(__name__)

__all__ = ["TemplateError", "Templates", "BUILTIN_PREFIX", "SHARED_PREFIX"]

BUILTIN_PREFIX = "builtin:"
SHARED_PREFIX = "shared:"
SCOPES = ("profile", "shared")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
_LOCK = threading.Lock()
MAX_TEMPLATES = 200


class TemplateError(ValueError):
    """Modèle invalide ou introuvable (message destiné à l'agent ou à l'interface)."""


def _f(name: str, ftype: str = "text", description: str = "", **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"name": name, "type": ftype}
    if description:
        out["description"] = description
    out.update(extra)
    return out


# Galerie : {nom: {kind, fr: {title, description, fields, prompt?}, en: {...}}}
_GALLERY: dict[str, dict[str, Any]] = {
    "contacts": {
        "kind": "records",
        "fr": {"title": "Contacts", "description": "Personnes et organisations : rôle, "
               "coordonnées professionnelles, contexte de la relation.",
               "fields": [
                   _f("nom", required=True), _f("organisation"), _f("role", description="Poste ou "
                   "fonction."),
                   _f("relation", "choice", values=["client", "fournisseur", "collègue",
                                                    "partenaire", "personnel", "autre"]),
                   _f("email"), _f("telephone"),
                   _f("dernier_contact", "date"), _f("sujets", "keywords"),
               ]},
        "en": {"title": "Contacts", "description": "People and organisations: role, work "
               "details, context of the relationship.",
               "fields": [
                   _f("name", required=True), _f("organisation"), _f("role", description="Job "
                   "or function."),
                   _f("relationship", "choice", values=["customer", "supplier", "colleague",
                                                        "partner", "personal", "other"]),
                   _f("email"), _f("phone"),
                   _f("last_contact", "date"), _f("topics", "keywords"),
               ]},
    },
    "lectures": {
        "kind": "records",
        "fr": {"title": "Lectures", "description": "Livres et articles lus ou à lire, avec avis.",
               "fields": [
                   _f("auteur", required=True),
                   _f("statut", "choice", values=["à lire", "en cours", "lu", "abandonné"]),
                   _f("note", "number", "Note de 0 à 5."), _f("lu_le", "date"),
                   _f("themes", "keywords"), _f("avis", description="Avis en quelques phrases."),
               ]},
        "en": {"title": "Reading list", "description": "Books and articles read or to read, "
               "with a review.",
               "fields": [
                   _f("author", required=True),
                   _f("status", "choice", values=["to read", "reading", "read", "dropped"]),
                   _f("rating", "number", "Rating from 0 to 5."), _f("read_on", "date"),
                   _f("themes", "keywords"), _f("review", description="Review in a few "
                                                                       "sentences."),
               ]},
    },
    "recettes": {
        "kind": "records",
        "fr": {"title": "Recettes", "description": "Recettes de cuisine : ingrédients, temps, "
               "occasion.",
               "fields": [
                   _f("plat", "choice", values=["entrée", "plat", "dessert", "boisson", "autre"]),
                   _f("ingredients", "keywords", "Ingrédients principaux."),
                   _f("temps_minutes", "number", "Temps total de préparation."),
                   _f("personnes", "number"),
                   _f("difficulte", "choice", values=["facile", "moyenne", "difficile"]),
                   _f("source", description="Livre, site ou personne."),
               ]},
        "en": {"title": "Recipes", "description": "Cooking recipes: ingredients, time, occasion.",
               "fields": [
                   _f("course", "choice", values=["starter", "main", "dessert", "drink",
                                                  "other"]),
                   _f("ingredients", "keywords", "Main ingredients."),
                   _f("time_minutes", "number", "Total preparation time."),
                   _f("servings", "number"),
                   _f("difficulty", "choice", values=["easy", "medium", "hard"]),
                   _f("source", description="Book, website or person."),
               ]},
    },
    "materiel": {
        "kind": "records",
        "fr": {"title": "Matériel et équipements", "description": "Inventaire : appareils, "
               "emplacement, garantie, état.",
               "fields": [
                   _f("categorie", description="Ex. serveur, réseau, PDA, imprimante."),
                   _f("modele"), _f("numero_serie"), _f("emplacement"),
                   _f("etat", "choice", values=["en service", "en stock", "en panne",
                                                "réformé"]),
                   _f("achete_le", "date"), _f("fin_garantie", "date"),
                   _f("mots_cles", "keywords"),
               ]},
        "en": {"title": "Equipment inventory", "description": "Inventory: devices, location, "
               "warranty, condition.",
               "fields": [
                   _f("category", description="E.g. server, network, handheld, printer."),
                   _f("model"), _f("serial_number"), _f("location"),
                   _f("condition", "choice", values=["in use", "in stock", "broken",
                                                     "retired"]),
                   _f("bought_on", "date"), _f("warranty_end", "date"),
                   _f("keywords", "keywords"),
               ]},
    },
    "reunions": {
        "kind": "records",
        "fr": {"title": "Comptes rendus de réunion", "description": "Réunions : participants, "
               "décisions, actions à suivre.",
               "fields": [
                   _f("date", "date", required=True), _f("participants", "keywords"),
                   _f("projet"), _f("decisions", description="Décisions prises."),
                   _f("actions", description="Qui fait quoi, pour quand."),
                   _f("prochaine_reunion", "date"),
               ]},
        "en": {"title": "Meeting notes", "description": "Meetings: attendees, decisions, follow-up "
               "actions.",
               "fields": [
                   _f("date", "date", required=True), _f("attendees", "keywords"),
                   _f("project"), _f("decisions", description="Decisions taken."),
                   _f("actions", description="Who does what, by when."),
                   _f("next_meeting", "date"),
               ]},
    },
    "veille-techno": {
        "kind": "veille",
        "fr": {"title": "Veille technologique", "description": "Outils, bibliothèques et "
               "annonces techniques, avec maturité et licence.",
               "fields": [
                   _f("type_source", "choice", values=["article", "vidéo", "publication",
                                                       "dépôt de code", "annonce", "autre"]),
                   _f("maturite", "choice", values=["expérimental", "bêta", "stable",
                                                    "abandonné"]),
                   _f("licence", description="Licence du projet, si connue."),
                   _f("pertinence", "choice", values=["haute", "moyenne", "basse"]),
               ]},
        "en": {"title": "Tech watch", "description": "Tools, libraries and technical "
               "announcements, with maturity and licence.",
               "fields": [
                   _f("source_type", "choice", values=["article", "video", "paper",
                                                       "code repository", "announcement",
                                                       "other"]),
                   _f("maturity", "choice", values=["experimental", "beta", "stable",
                                                    "abandoned"]),
                   _f("licence", description="Project licence, if known."),
                   _f("relevance", "choice", values=["high", "medium", "low"]),
               ]},
    },
    "photos-souvenirs": {
        "kind": "photos",
        "fr": {"title": "Photos souvenirs", "description": "Photos de famille et de voyage : "
               "lieu, événement, saison.",
               "fields": [
                   _f("description", description="Ce qui est visible sur la photo, en une ou "
                      "deux phrases, sans supposer ce qu'on ne voit pas."),
                   _f("lieu", description="Type de lieu visible ; ville ou pays seulement "
                      "si un panneau ou un monument l'indique."),
                   _f("evenement", "choice", values=["voyage", "fête", "repas", "sortie",
                                                     "quotidien", "autre", "indéterminé"]),
                   _f("interieur_exterieur", "choice",
                      values=["intérieur", "extérieur", "indéterminé"]),
                   _f("saison", "choice", values=["printemps", "été", "automne", "hiver",
                                                  "indéterminé"],
                      description="Seulement si la végétation ou la météo la montrent."),
                   _f("personnes", "number", "Nombre de personnes visibles."),
                   _f("mots_cles", "keywords"),
               ],
               "prompt": "Décris la photo en français, sans identifier les personnes."},
        "en": {"title": "Memories", "description": "Family and travel photos: place, event, "
               "season.",
               "fields": [
                   _f("description", description="What is visible in the photo, in one or two "
                      "sentences, without assuming what cannot be seen."),
                   _f("place", description="Kind of place visible; city or country only if "
                      "a sign or a landmark shows it."),
                   _f("event", "choice", values=["trip", "party", "meal", "outing",
                                                 "daily life", "other", "undetermined"]),
                   _f("indoor_outdoor", "choice", values=["indoor", "outdoor", "undetermined"]),
                   _f("season", "choice", values=["spring", "summer", "autumn", "winter",
                                                  "undetermined"],
                      description="Only if vegetation or weather show it."),
                   _f("people", "number", "Number of people visible."),
                   _f("keywords", "keywords"),
               ],
               "prompt": "Describe the photo in English, without identifying people."},
    },
}


def _lang(lang: str) -> str:
    return "fr" if str(lang or "").lower().startswith("fr") else "en"


def shared_root(hermes_home: Path) -> Path:
    """Dossier commun à tous les profils : racine Hermes, sinon le dossier du profil."""
    try:
        from hermes_constants import get_default_hermes_root

        root = Path(get_default_hermes_root(home=hermes_home))
        if str(root).strip():
            return root
    except Exception:  # Hermes absent (tests) ou ancien : modèles propres au profil
        pass
    return Path(hermes_home)


def _validate(kind: str, schema: Any) -> list[dict[str, Any]]:
    if kind not in collection_types.KINDS:
        raise TemplateError(f"kind inconnu : {kind!r} ({', '.join(collection_types.KINDS)})")
    try:
        fields = normalize_schema(schema, reserved=collection_types.reserved_names(kind),
                                  allow_empty=kind != "photos")
    except SchemaError as exc:
        raise TemplateError(f"schéma invalide : {exc}") from exc
    if not fields:
        raise TemplateError("un modèle doit contenir au moins un champ")
    return [f.to_dict() for f in fields]


class Templates:
    """Galerie + modèles enregistrés du profil (+ modèles partagés si ``shared``)."""

    def __init__(self, hermes_home: Path, *, shared: bool = False,
                 path: Optional[Path] = None, shared_path: Optional[Path] = None) -> None:
        """``shared`` : option ``templates_shared`` ; sans elle, le fichier commun n'est ni lu
        ni écrit."""
        self.path = Path(path) if path else Path(hermes_home) / "whoosh-memory" / "templates.json"
        self.shared = bool(shared)
        self.shared_path = Path(shared_path) if shared_path else \
            shared_root(Path(hermes_home)) / "whoosh-memory" / "shared-templates.json"

    # -- stockage --

    def _file(self, scope: str) -> Path:
        return self.shared_path if scope == "shared" else self.path

    def _load(self, scope: str = "profile") -> dict[str, dict[str, Any]]:
        if scope == "shared" and not self.shared:
            return {}
        try:
            data = json.loads(self._file(scope).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict[str, dict[str, Any]], scope: str = "profile") -> None:
        path = self._file(scope)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _check_scope(self, scope: str) -> str:
        scope = scope or "profile"
        if scope not in SCOPES:
            raise TemplateError(f"scope inconnu : {scope!r} (profile, shared)")
        if scope == "shared" and not self.shared:
            raise TemplateError("le partage des modèles entre agents est désactivé (réglage "
                                "templates_shared)")
        return scope

    # -- lecture --

    def list(self, lang: str = "fr", kind: str = "") -> list[dict[str, Any]]:
        """Modèles d'un type (tous sinon) : schéma proposé, galerie, puis modèles enregistrés.
        Chaque entrée : ``{id, kind, title, description, schema, prompt?, source}`` avec
        ``source`` = ``default`` | ``builtin`` | ``user`` et, pour un modèle enregistré, ``scope``
        = ``profile`` | ``shared``."""
        lang = _lang(lang)
        out: list[dict[str, Any]] = []
        for k in collection_types.KINDS:
            if kind and k != kind:
                continue
            out.append({
                "id": f"{BUILTIN_PREFIX}default-{k}", "kind": k, "source": "default",
                "title": "Schéma proposé" if lang == "fr" else "Proposed schema",
                "description": "", "schema": collection_types.default_schema(k, lang),
            })
        for name, item in _GALLERY.items():
            if kind and item["kind"] != kind:
                continue
            text = item[lang]
            entry = {
                "id": BUILTIN_PREFIX + name, "kind": item["kind"], "source": "builtin",
                "title": text["title"], "description": text["description"],
                "schema": {"fields": copy.deepcopy(text["fields"])},
            }
            if text.get("prompt"):
                entry["prompt"] = text["prompt"]
            out.append(entry)
        for scope, prefix in (("profile", ""), ("shared", SHARED_PREFIX)):
            user = sorted(self._load(scope).items(),
                          key=lambda kv: fold(kv[1].get("title") or kv[0]))
            for tid, item in user:
                if kind and item.get("kind") != kind:
                    continue
                out.append({**copy.deepcopy(item), "id": prefix + tid, "source": "user",
                            "scope": scope})
        return out

    def get(self, template_id: str, lang: str = "fr") -> dict[str, Any]:
        template_id = str(template_id or "").strip()
        for item in self.list(lang):
            if item["id"] == template_id or item["id"] == BUILTIN_PREFIX + template_id:
                return item
        known = ", ".join(t["id"] for t in self.list(lang)) or "aucun"
        raise TemplateError(f"modèle inconnu : {template_id!r} (modèles : {known})")

    # -- écriture --

    def save(self, *, title: str, kind: str, schema: Any, description: str = "",
             prompt: str = "", template_id: str = "", created_by: str = "",
             scope: str = "profile") -> dict[str, Any]:
        """Crée ou remplace un modèle enregistré ; l'identifiant est déduit du titre.
        ``scope="shared"`` : fichier commun aux profils, seulement si l'option est active."""
        scope = self._check_scope(scope)
        title = (title or "").strip()
        if not title:
            raise TemplateError("title est obligatoire")
        tid = (template_id or fold(title).replace(" ", "-")).strip().lower()
        if tid.startswith(SHARED_PREFIX):
            tid = tid[len(SHARED_PREFIX):]
        tid = re.sub(r"[^a-z0-9_-]+", "-", tid).strip("-")[:40]
        if tid.startswith(BUILTIN_PREFIX.rstrip(":")) or not _ID_RE.match(tid):
            raise TemplateError("identifiant de modèle invalide : 2 à 40 caractères, minuscules, "
                                "chiffres, '-' ou '_'")
        fields = _validate(kind, schema)
        entry: dict[str, Any] = {
            "kind": kind, "title": title[:80], "description": (description or "").strip()[:400],
            "schema": {"fields": fields}, "updated_at": int(time.time()),
        }
        if prompt and kind == "photos":
            entry["prompt"] = prompt.strip()
        if created_by:
            entry["created_by"] = created_by
        with _LOCK:
            data = self._load(scope)
            if tid not in data and len(data) >= MAX_TEMPLATES:
                raise TemplateError(f"trop de modèles enregistrés ({MAX_TEMPLATES} au plus)")
            data[tid] = entry
            self._save(data, scope)
        prefix = SHARED_PREFIX if scope == "shared" else ""
        return {**entry, "id": prefix + tid, "source": "user", "scope": scope}

    def delete(self, template_id: str) -> dict[str, Any]:
        tid = str(template_id or "").strip()
        if tid.startswith(BUILTIN_PREFIX):
            raise TemplateError("les modèles fournis par le plugin ne se suppriment pas")
        scope = "shared" if tid.startswith(SHARED_PREFIX) else "profile"
        self._check_scope(scope)
        key = tid[len(SHARED_PREFIX):] if scope == "shared" else tid
        with _LOCK:
            data = self._load(scope)
            if key not in data:
                raise TemplateError(f"modèle enregistré inconnu : {tid!r}")
            data.pop(key)
            self._save(data, scope)
        return {"deleted": tid}
