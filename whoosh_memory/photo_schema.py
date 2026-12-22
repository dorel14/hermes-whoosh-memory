"""Schémas de champs définis par l'utilisateur pour les collections (photos, documents, veille,
fiches). Le nom du module est historique : les photos ont été le premier type à en avoir un.

Un schéma se donne sous l'une de ces formes :

1. **Exemple de fiche** (le plus simple) — les valeurs servent d'indications :
   ``{"contexte": "cabine / extérieur / lit / etc.", "niveau": "soft / suggestif / nsfw",
   "mots_cles": ["hiver", "selfie"], "description_courte": "…"}``

   - une liste → champ ``keywords`` ;
   - un nombre → champ ``number`` ;
   - un texte « a / b / c » **sans** « etc. » → champ ``choice`` aux valeurs a, b, c ;
   - tout autre texte → champ ``text`` (le texte devient l'indication donnée au modèle).

2. **Forme explicite** : ``{"niveau": {"type": "choice", "values": [...], "description": "…"}}``
   ou ``{"fields": [{"name": "niveau", "type": "choice", ...}, ...]}``.

Types : ``text`` | ``choice`` | ``keywords`` | ``number`` | ``date`` (``AAAA-MM-JJ``) |
``embedding`` (recherche par le sens sur les champs ``source`` ; déclaré, calculé quand whoosh-ng
fournira la recherche vectorielle). ``required`` : valeur obligatoire quand l'agent remplit une
fiche. ``filename`` (et ``path``) sont remplis par le plugin, jamais demandés au modèle.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

__all__ = [
    "PhotoField",
    "SchemaError",
    "filled_fields",
    "normalize_date",
    "validate_record",
    "normalize_schema",
    "schema_hash",
    "build_prompt",
    "PROMPT_MODES",
    "build_json_schema",
    "validate_values",
    "fold",
]

TYPES = ("text", "choice", "keywords", "number", "date", "embedding")
_ALIASES = {"tags": "keywords", "list": "keywords", "enum": "choice", "select": "choice",
            "datetime": "date", "vector": "embedding", "semantic": "embedding"}
_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?")
AUTO_FIELDS = {"filename", "path"}
RESERVED = {
    "doc_id", "kind", "content", "sha256", "mtime", "described_by", "chunk", "title", "tags",
    "added_by", "meta", "width", "height", "taken_at",
}
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_FIELDS = 30
MAX_TEXT = 2000


class SchemaError(ValueError):
    """Schéma de photos invalide (message destiné à l'agent)."""


@dataclass
class PhotoField:
    name: str
    type: str
    description: str = ""
    values: list[str] = field(default_factory=list)
    source: list[str] = field(default_factory=list)  # embedding : champs vectorisés
    required: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for key in ("values", "source"):
            if not data[key]:
                data.pop(key)
        if not data["required"]:
            data.pop("required")
        return data


def filled_fields(fields: list[PhotoField]) -> list[PhotoField]:
    """Champs qui reçoivent une valeur (tous sauf ``embedding``, calculé)."""
    return [f for f in fields if f.type != "embedding"]


def normalize_date(value: Any) -> str:
    """``AAAA-MM-JJ`` depuis une date ISO, ``JJ/MM/AAAA``, ``D:AAAAMMJJ`` (PDF), un horodatage ou
    un objet date ; ``""`` si illisible. Mois ou jour absents : 01."""
    if value in (None, ""):
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        from datetime import datetime, timezone

        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return ""
    text = str(value).strip()
    if text.startswith("D:"):  # métadonnée PDF : D:20240131120000+01'00'
        digits = text[2:10]
        text = f"{digits[:4]}-{digits[4:6] or '01'}-{digits[6:8] or '01'}"
    m = re.match(r"^(\d{1,2})[/.](\d{1,2})[/.](\d{4})", text)
    if m:
        text = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    m = _DATE_RE.match(text)
    if not m:
        return ""
    year, month, day = int(m.group(1)), int(m.group(2) or 1), int(m.group(3) or 1)
    from datetime import date

    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return ""


def fold(text: str) -> str:
    """Minuscules sans accents, espaces normalisés (comparaison des valeurs de choix)."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", text).strip().lower()


def _infer(name: str, sample: Any) -> PhotoField:
    if isinstance(sample, (list, tuple)):
        hint = ", ".join(str(s) for s in sample)
        return PhotoField(name, "keywords", f"mots-clés, ex. : {hint}" if hint else "")
    if isinstance(sample, bool):
        return PhotoField(name, "choice", "", ["oui", "non"])
    if isinstance(sample, (int, float)):
        return PhotoField(name, "number")
    text = str(sample or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) or fold(text) in ("date", "aaaa-mm-jj",
                                                                    "yyyy-mm-dd"):
        return PhotoField(name, "date")
    parts = [p.strip() for p in re.split(r"\s*/\s*", text) if p.strip()]
    if len(parts) >= 2 and not re.search(r"\betc\b", fold(text)):
        return PhotoField(name, "choice", "", parts)
    return PhotoField(name, "text", f"ex. : {text}" if text else "")


def _explicit(name: str, spec: dict[str, Any]) -> PhotoField:
    ftype = str(spec.get("type") or "text").strip().lower()
    ftype = _ALIASES.get(ftype, ftype)
    if ftype not in TYPES:
        raise SchemaError(f"champ '{name}' : type inconnu {ftype!r} ({', '.join(TYPES)})")
    values = [str(v).strip() for v in (spec.get("values") or spec.get("choices") or [])]
    values = [v for v in values if v]
    if ftype == "choice" and len(values) < 2:
        raise SchemaError(f"champ '{name}' : un choix demande au moins 2 valeurs")
    source = spec.get("source") or []
    source = [source] if isinstance(source, str) else source
    source = [fold(str(v)).replace(" ", "_").replace("-", "_") for v in source if str(v).strip()]
    if ftype == "embedding" and not source:
        raise SchemaError(f"champ '{name}' : une recherche par le sens demande des champs source")
    return PhotoField(
        name, ftype, str(spec.get("description") or "").strip(),
        values if ftype == "choice" else [],
        source if ftype == "embedding" else [],
        bool(spec.get("required")) and ftype != "embedding",
    )


def normalize_schema(spec: Any, *, reserved: Iterable[str] = (),
                     allow_empty: bool = False) -> list[PhotoField]:
    """Schéma (exemple de fiche ou forme explicite) → liste de champs validés.

    ``reserved`` : noms de champs de base du type de collection, interdits en plus de
    :data:`RESERVED`. ``allow_empty`` : schéma vide accepté (documents, veille, fiches)."""
    if spec in (None, "", {}, []) and allow_empty:
        return []
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except ValueError as exc:
            raise SchemaError("photo_schema n'est pas du JSON valide") from exc
    if isinstance(spec, dict) and isinstance(spec.get("fields"), list):
        items = [(str(f.get("name") or ""), f) for f in spec["fields"] if isinstance(f, dict)]
    elif isinstance(spec, dict):
        items = list(spec.items())
    else:
        raise SchemaError("photo_schema doit être un objet JSON")
    fields: list[PhotoField] = []
    seen: set[str] = set()
    forbidden = RESERVED | {str(r) for r in reserved}
    for raw_name, value in items:
        name = fold(raw_name).replace(" ", "_").replace("-", "_")
        if name in AUTO_FIELDS:
            continue  # rempli par le plugin
        if not NAME_RE.match(name):
            raise SchemaError(f"nom de champ invalide : {raw_name!r} (a-z, 0-9, _ ; 40 max.)")
        if name in forbidden:
            raise SchemaError(f"nom de champ réservé : {name}")
        if name in seen:
            raise SchemaError(f"champ en double : {name}")
        seen.add(name)
        is_explicit = isinstance(value, dict) and (
            "type" in value or "values" in value or "choices" in value
        )
        fields.append(_explicit(name, value) if is_explicit else _infer(name, value))
    names = {f.name: f for f in fields}
    for f in fields:
        unknown = [s for s in f.source if s not in names]
        if unknown:
            raise SchemaError(f"champ '{f.name}' : source inconnue {', '.join(unknown)}")
        bad = [s for s in f.source if names[s].type not in ("text", "keywords", "choice")]
        if bad:
            raise SchemaError(f"champ '{f.name}' : source non textuelle {', '.join(bad)}")
    if not filled_fields(fields) and not allow_empty:
        raise SchemaError("le schéma ne contient aucun champ à remplir")
    if len(fields) > MAX_FIELDS:
        raise SchemaError(f"trop de champs ({len(fields)} > {MAX_FIELDS})")
    return fields


def schema_hash(fields: list[PhotoField]) -> str:
    raw = json.dumps([f.to_dict() for f in fields], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


PROMPT_MODES = ("complete", "replace")


def build_prompt(fields: list[PhotoField], instructions: str = "", mode: str = "complete",
                 language: str = "French") -> str:
    """Consigne envoyée au modèle de vision.

    ``instructions`` : consigne propre à la collection. ``mode="complete"`` (défaut) la place
    avant les consignes générées pour les champs ; ``mode="replace"`` l'envoie seule (utile pour
    un petit modèle comme moondream, qui répond en texte libre : la réponse va alors dans le champ
    « description… »). Les marqueurs ``{fields}`` et ``{champs}`` de la consigne sont remplacés par
    la liste des champs. ``language`` : langue des valeurs écrites par le modèle (ex. « French »).
    """
    instructions = (instructions or "").strip()
    fields = filled_fields(fields)
    names = ", ".join(f.name for f in fields)
    instructions = instructions.replace("{fields}", names).replace("{champs}", names)
    if instructions and mode == "replace":
        return instructions
    generated = _field_prompt(fields, language)
    if not instructions:
        return generated
    return instructions + "\n\n" + generated


def _field_prompt(fields: list[PhotoField], language: str = "French") -> str:
    lines = [
        "Describe this image for indexing. Answer ONLY with a JSON object with exactly these "
        f"keys; write the text values in {language or 'French'}:",
    ]
    for f in fields:
        if f.type == "choice":
            rule = "exactly one value among: " + " | ".join(f.values)
        elif f.type == "keywords":
            rule = "list of 3 to 12 short keywords"
        elif f.type == "number":
            rule = "number"
        elif f.type == "date":
            rule = "date YYYY-MM-DD"
        else:
            rule = "short text"
        hint = f" — {f.description}" if f.description else ""
        lines.append(f'- "{f.name}" ({rule}){hint}')
    lines.append("If something is not visible, use an empty string (or [] for a list).")
    return "\n".join(lines)


def build_json_schema(fields: list[PhotoField]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    fields = filled_fields(fields)
    for f in fields:
        if f.type == "choice":
            props[f.name] = {"type": "string", "enum": [*f.values, ""]}
        elif f.type == "keywords":
            props[f.name] = {"type": "array", "items": {"type": "string"}}
        elif f.type == "number":
            props[f.name] = {"type": ["number", "null"]}
        else:
            props[f.name] = {"type": "string"}
        if f.description:
            props[f.name]["description"] = f.description
    return {
        "type": "object",
        "properties": props,
        "required": [f.name for f in fields],
        "additionalProperties": False,
    }


_JSON_RE = re.compile(r"\{.*\}", re.S)


def _parse(payload: Any) -> dict[str, Any] | None:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        match = _JSON_RE.search(payload)
        if match:
            try:
                data = json.loads(match.group(0))
                return data if isinstance(data, dict) else None
            except ValueError:
                return None
    return None


# -- contrat de schéma (SPEC v0.17, phase E) -------------------------------------------

try:
    from whoosh_modern.schema_contract import FieldSpec, QualityReport
except Exception:  # whoosh_modern absent : même interface, sans dépendance

    @dataclass(frozen=True)
    class FieldSpec:  # type: ignore[no-redef]
        field: Any
        coerce: Any = None
        on_error: str = "null"
        default: Any = None
        keep_raw: Any = None
        required: bool = True

        def convert(self, value: Any) -> Any:
            return value if self.coerce is None else self.coerce(value)

    QualityReport = None  # type: ignore[assignment,misc]


def undetermined_value(f: PhotoField) -> str:
    """Valeur « indéterminé » (ou équivalent) de la liste d'un champ choix, ``""`` s'il n'y en a
    pas."""
    return next((v for v in f.values if fold(v) in UNDETERMINED), "")


def _coerce(f: PhotoField) -> Any:
    """Conversion d'une valeur brute pour le type du champ ; ``ValueError`` si elle ne convient
    pas."""
    if f.type == "choice":
        lookup = {fold(v): v for v in f.values}

        def choice(raw: Any) -> str:
            value = raw if not isinstance(raw, list) else (raw or [""])[0]
            chosen = lookup.get(fold(value))
            if chosen is None:
                raise ValueError(f"valeur hors liste {raw!r}")
            return chosen
        return choice
    if f.type == "keywords":
        def keywords(raw: Any) -> list[str]:
            items = raw if isinstance(raw, list) else re.split(r"[,;\n]", str(raw))
            out: list[str] = []
            for item in items:
                kw = fold(str(item)).strip("#").strip()
                if kw and kw not in out:
                    out.append(kw)
            return out[:30]
        return keywords
    if f.type == "number":
        def number(raw: Any) -> float:
            try:
                return float(str(raw).replace(",", "."))
            except ValueError:
                raise ValueError(f"nombre attendu, reçu {raw!r}") from None
        return number
    if f.type == "date":
        def date(raw: Any) -> str:
            out = normalize_date(raw)
            if not out:
                raise ValueError(f"date attendue (AAAA-MM-JJ), reçu {raw!r}")
            return out
        return date

    def text(raw: Any) -> str:
        return (", ".join(map(str, raw)) if isinstance(raw, list) else str(raw)).strip()[:MAX_TEXT]
    return text


def field_specs(fields: list[PhotoField]) -> dict[str, Any]:
    """Schéma d'une collection traduit en ``FieldSpec`` de whoosh-ng : conversion par type,
    ``required``, et pour un choix ``on_error="default"`` vers sa valeur « indéterminé » quand la
    liste en a une (sinon la valeur reste vide)."""
    specs: dict[str, Any] = {}
    for f in filled_fields(fields):
        fallback = undetermined_value(f) if f.type == "choice" else ""
        specs[f.name] = FieldSpec(
            field=f.type, coerce=_coerce(f), required=f.required,
            on_error="default" if fallback else "null", default=fallback or None,
        )
    return specs


@dataclass
class ContractResult:
    """Valeurs d'une réponse du modèle passées par le contrat du schéma.

    ``corrections`` : valeurs hors liste remplacées par « indéterminé » (``{field, value}``) ;
    ``missing`` : champs obligatoires vides ; ``invalid`` : réponse inexploitable ;
    ``errors`` : messages lisibles (avertissements de l'indexation)."""

    values: dict[str, Any]
    errors: list[str] = field(default_factory=list)
    corrections: list[dict[str, Any]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    invalid: bool = False
    free_text: bool = False


def apply_contract(data: dict[str, Any], fields: list[PhotoField],
                   report: Any = None) -> ContractResult:
    """Convertit ``data`` champ par champ avec :func:`field_specs`. Une valeur qui ne convient
    pas suit ``on_error`` du champ (« indéterminé » ou vide) et est comptée dans ``report``
    (``QualityReport`` de whoosh-ng) si donné."""
    fields = filled_fields(fields)
    specs = field_specs(fields)
    folded = {fold(k).replace(" ", "_"): v for k, v in data.items()}
    result = ContractResult(values={})
    for f in fields:
        spec = specs[f.name]
        raw = data.get(f.name, folded.get(f.name))
        if raw in (None, "", []):
            result.values[f.name] = _empty(f)
            if f.required:
                result.missing.append(f.name)
            continue
        try:
            result.values[f.name] = spec.convert(raw)
        except (ValueError, TypeError) as exc:
            if report is not None:
                report.record(f.name, raw if isinstance(raw, (str, int, float)) else str(raw))
            if spec.on_error == "default":
                result.values[f.name] = spec.default
                result.corrections.append({"field": f.name, "value": str(raw)[:80]})
                result.errors.append(f"{f.name} : {exc}, remplacée par {spec.default!r}")
            else:
                result.values[f.name] = _empty(f)
                result.errors.append(f"{f.name} : {exc}")
                if f.required:
                    result.missing.append(f.name)
    return result


def validate_photo(payload: Any, fields: list[PhotoField]) -> ContractResult:
    """Réponse du modèle de vision → :class:`ContractResult`.

    Une réponse en texte libre (outil sans consigne, ex. légende moondream) est rangée dans le
    premier champ texte dont le nom contient « description » (à défaut le premier champ texte) ;
    les autres champs restent vides (``free_text``)."""
    fields = filled_fields(fields)
    data = _parse(payload)
    if data is None:
        values, errors = _free_text(str(payload or "").strip(), fields)
        return ContractResult(values, errors, invalid=not any(values.values()), free_text=True,
                              missing=[f.name for f in fields
                                       if f.required and values.get(f.name) in ("", None, [])])
    folded = {fold(k).replace(" ", "_"): v for k, v in data.items()}
    if not any(f.name in data or f.name in folded for f in fields):
        # objet sans aucun des champs (ex. {"caption": ...} d'un backend en consigne libre) :
        # traité comme du texte libre, sans relire le JSON (sinon boucle sans fin).
        text = next((str(data[k]) for k in ("description", "caption", "text", "answer")
                     if data.get(k)), "")
        values, errors = _free_text(text or json.dumps(data, ensure_ascii=False), fields)
        return ContractResult(values, errors, invalid=not any(values.values()), free_text=True,
                              missing=[f.name for f in fields
                                       if f.required and values.get(f.name) in ("", None, [])])
    return apply_contract(data, fields)


def validate_values(payload: Any, fields: list[PhotoField]) -> tuple[dict[str, Any], list[str]]:
    """Réponse du modèle → valeurs typées et liste des problèmes rencontrés (voir
    :func:`validate_photo`)."""
    result = validate_photo(payload, fields)
    return result.values, result.errors


def _free_text(text: str, fields: list[PhotoField]) -> tuple[dict[str, Any], list[str]]:
    """Réponse non structurée : le texte va dans le premier champ texte « description » (à
    défaut le premier champ texte), les autres restent vides."""
    texts = [f for f in fields if f.type == "text"]
    first_text = next((f for f in texts if "description" in f.name), None) or (
        texts[0] if texts else None
    )
    if not text or first_text is None:
        return {f.name: _empty(f) for f in fields}, ["réponse non JSON et inexploitable"]
    values = {f.name: _empty(f) for f in fields}
    values[first_text.name] = text[:MAX_TEXT]
    return values, ["réponse en texte libre : seul le champ " + first_text.name + " est rempli"]


def validate_record(data: Any, fields: list[PhotoField]) -> dict[str, Any]:
    """Valeurs données par l'agent (fiche, veille, note) : typées, sinon :class:`SchemaError`
    qui liste tous les problèmes (valeur hors liste, type, champ obligatoire, champ inconnu)."""
    if data in (None, ""):
        data = {}
    if not isinstance(data, dict):
        raise SchemaError("fields doit être un objet {champ: valeur}")
    filled = filled_fields(fields)
    known = {f.name for f in filled}
    unknown = sorted(k for k in data if fold(k).replace(" ", "_") not in known)
    problems = [f"champ(s) inconnu(s) : {', '.join(unknown)}"] if unknown else []
    # Même contrat que les photos (FieldSpec), mais strict : l'agent peut corriger sa fiche, donc
    # une valeur hors liste est une erreur, pas un « indéterminé ».
    result = apply_contract(data, filled) if filled else ContractResult({})
    problems += [e.split(", remplacée par")[0] for e in result.errors]
    values = {**result.values, **{c["field"]: "" for c in result.corrections}}
    missing = [f.name for f in filled if f.required and values.get(f.name) in ("", None, [])]
    if missing:
        problems.append("obligatoire(s) : " + ", ".join(missing))
    if problems:
        lines = [f"- {f.name} ({_describe(f)})" for f in filled]
        raise SchemaError("; ".join(problems) + "\nChamps attendus :\n" + "\n".join(lines))
    return values


def _describe(f: PhotoField) -> str:
    label = {"keywords": "liste de mots-clés", "number": "nombre", "date": "date AAAA-MM-JJ"}
    out = ("une valeur parmi : " + " | ".join(f.values) if f.type == "choice"
           else label.get(f.type, "texte"))
    return out + (", obligatoire" if f.required else "")


def _empty(f: PhotoField) -> Any:
    return [] if f.type == "keywords" else (None if f.type == "number" else "")


#: Valeurs d'un champ « choix » qui disent que le modèle n'a pas pu trancher.
UNDETERMINED = frozenset({"indetermine", "inconnu", "undetermined", "unknown", "n/a"})


def record_problems(fields: list[PhotoField], values: dict[str, Any]) -> list[dict[str, str]]:
    """Écarts d'une fiche indexée avec son schéma : ``[{"field", "issue"}]``.

    ``issue`` : ``required`` (obligatoire et vide), ``empty`` (vide), ``choice`` (valeur hors des
    choix) ou ``undetermined`` (« indéterminé » et équivalents). Sert à l'aperçu des collections.
    """
    out: list[dict[str, str]] = []
    for f in filled_fields(fields):
        value = values.get(f.name)
        if value in (None, "", []):
            out.append({"field": f.name, "issue": "required" if f.required else "empty"})
            continue
        if f.type == "choice":
            folded = fold(str(value))
            if folded in UNDETERMINED:
                out.append({"field": f.name, "issue": "undetermined"})
            elif f.values and folded not in {fold(v) for v in f.values}:
                out.append({"field": f.name, "issue": "choice"})
    return out


def parse_sensitive_rule(rule: Any) -> dict[str, set[str]]:
    """Règle des images sensibles : ``"niveau: nsfw, sensuel; contenu: adulte"`` →
    ``{champ: {valeurs repliées}}``."""
    out: dict[str, set[str]] = {}
    for part in str(rule or "").split(";"):
        name, _, values = part.partition(":")
        name = name.strip()
        vals = {fold(v) for v in values.split(",") if v.strip()}
        if name and vals:
            out.setdefault(name, set()).update(vals)
    return out


def is_sensitive(values: dict[str, Any], rule: dict[str, set[str]]) -> bool:
    """Vrai si l'une des valeurs de la fiche correspond à la règle (choix ou mots-clés)."""
    for name, wanted in rule.items():
        value = values.get(name)
        items = value if isinstance(value, list) else [value]
        if any(fold(str(v)) in wanted for v in items if v not in (None, "")):
            return True
    return False
