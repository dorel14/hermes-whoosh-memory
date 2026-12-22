"""Index dédié aux skills Hermes : un document par section, recherche regroupée par skill.

Chaque skill (un dossier contenant ``SKILL.md``) produit :

- un document ``summary`` (nom, description, tags, skills liés) ;
- un document ``section`` par titre ``##`` / ``###`` de ``SKILL.md`` ;
- un document ``reference`` par section des fichiers annexes (``*.md`` / ``*.txt``).

L'indexation est incrémentale : ``manifest.json`` garde ``(mtime_ns, taille)``
de chaque fichier ; seuls les skills modifiés sont réindexés et les skills
disparus sont retirés. La découverte des dossiers et la liste des skills
désactivés suivent la configuration de Hermes (lue par ``hermes_cli.config``,
API publique) et les mêmes règles d'exclusion que ses scanners.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from .search import natural_query

logger = logging.getLogger(__name__)

__all__ = ["SkillsIndex", "parse_skill", "SkillDoc"]

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_TAG_RE = re.compile(r"<[^>]+>")
_ANNEX_SUFFIXES = {".md", ".txt"}


# -- intégration Hermes (repli autonome si absent) -----------------------------


# Mêmes règles que les scanners de skills de Hermes (agent/skill_utils.py), réimplémentées ici :
# ce module est interne à Hermes, un plugin du catalogue ne doit pas l'importer.
_EXCLUDED_SKILL_DIRS = frozenset((
    ".git", ".github", ".hub", ".archive", ".curator_backups", ".locks", ".venv", "venv",
    "node_modules", "site-packages", "__pycache__", ".tox", ".nox", ".pytest_cache",
    ".mypy_cache", ".ruff_cache",
))
_SKILL_SUPPORT_DIRS = frozenset(("references", "templates", "assets", "scripts"))
_ESSENTIAL_SKILLS = frozenset({"hermes-agent"})  # jamais désactivable dans Hermes


def _skills_config(hermes_home: Optional[Path] = None) -> dict[str, Any]:
    from .hermes_config import read_config

    skills = read_config(hermes_home).get("skills")
    return skills if isinstance(skills, dict) else {}


def _config_path(entry: str, hermes_home: Path) -> Path:
    path = Path(os.path.expanduser(os.path.expandvars(entry)))
    return path if path.is_absolute() else hermes_home / path


def default_skills_dirs(hermes_home: Path) -> Callable[[], list[Path]]:
    """Répertoires de skills comme Hermes : ``<home>/skills``, ``skills.create_dir``, puis
    ``skills.external_dirs`` (dossiers existants, sans doublon)."""

    def dirs() -> list[Path]:
        from .hermes_config import string_list

        cfg = _skills_config(hermes_home)
        found: list[Path] = [hermes_home / "skills"]
        create_dir = str(cfg.get("create_dir") or "").strip()
        candidates = [create_dir] if create_dir else []
        candidates += string_list(cfg.get("external_dirs"))
        for entry in candidates:
            path = _config_path(entry, hermes_home)
            try:
                path = path.resolve()
            except OSError:
                continue
            if path.is_dir() and path not in [p.resolve() for p in found]:
                found.append(path)
        return found

    return dirs


def default_disabled_skills(platform: Optional[str] = None) -> set[str]:
    """Skills désactivés : ``skills.disabled`` et ``skills.platform_disabled.<plateforme>``.

    ``platform`` : canal de la conversation (telegram, discord, cli…), transmis par Hermes à
    l'initialisation du fournisseur de mémoire ; à défaut, les variables d'environnement de
    Hermes."""
    from .hermes_config import string_list

    cfg = _skills_config()
    disabled = set(string_list(cfg.get("disabled")))
    platform = (platform or os.environ.get("HERMES_PLATFORM")
                or os.environ.get("HERMES_SESSION_PLATFORM"))
    per_platform = cfg.get("platform_disabled")
    if platform and isinstance(per_platform, dict):
        disabled |= set(string_list(per_platform.get(platform)))
    return disabled - _ESSENTIAL_SKILLS


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    text = text.removeprefix("\ufeff")  # BOM
    if not text.startswith("---"):
        return {}, text
    match = re.search(r"\n---\s*\n", text[3:])
    if not match:
        return {}, text
    raw, body = text[3 : match.start() + 3], text[match.end() + 3 :]
    try:
        import yaml

        data = yaml.safe_load(raw)
        return (data if isinstance(data, dict) else {}), body
    except Exception:
        data = {}
        for line in raw.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                data[key.strip()] = value.strip()
        return data, body


def _is_excluded(path: Path, root: Path) -> bool:
    """Dossiers techniques (VCS, dépendances, caches) et dossiers d'annexes d'un skill."""
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        parts = path.parts
    if any(part in _EXCLUDED_SKILL_DIRS for part in parts):
        return True
    return any(
        part in _SKILL_SUPPORT_DIRS and (root.joinpath(*parts[:idx]) / "SKILL.md").exists()
        for idx, part in enumerate(parts[:-1])
        if idx > 0
    )


# -- parser ---------------------------------------------------------------------


@dataclass
class SkillDoc:
    kind: str  # summary | section | reference
    heading: str
    content: str
    path: str


@dataclass
class ParsedSkillDocs:
    name: str
    category: str
    description: str
    tags: list[str]
    related: list[str]
    version: str
    docs: list[SkillDoc] = field(default_factory=list)
    #: Règles d'affichage de Hermes : ``platforms`` (systèmes), ``session_platforms`` (canaux),
    #: ``requires_toolsets``/``requires_tools``, ``fallback_for_toolsets``/``fallback_for_tools``.
    visibility: dict[str, list[str]] = field(default_factory=dict)


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [v.strip() for v in value.strip("[]").split(",") if v.strip()]
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _split_sections(body: str) -> list[tuple[str, str]]:
    """Découpe en ``(chemin_de_titre, texte)`` sur les titres ##/###, hors blocs de code."""
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    current: list[str] = []
    current_heading = ""
    in_fence = False

    def flush() -> None:
        text = "\n".join(current).strip()
        if text:
            sections.append((current_heading, text))

    for line in body.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            current.append(line)
            continue
        match = None if in_fence else _HEADING_RE.match(line)
        if match and len(match.group(1)) in (2, 3):
            flush()
            current = []
            level, title = len(match.group(1)), match.group(2).strip()
            stack = [(lv, t) for lv, t in stack if lv < level] + [(level, title)]
            current_heading = " > ".join(t for _lv, t in stack)
            continue
        if match and len(match.group(1)) == 1:
            continue  # le titre H1 est déjà porté par le résumé
        current.append(line)
    flush()
    return sections


def _chunk(text: str, size: int) -> list[str]:
    """Découpe un texte trop long sur les paragraphes, sans couper un bloc de code."""
    if len(text) <= size:
        return [text]
    blocks: list[str] = []
    buf: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        buf.append(line)
        if not in_fence and not line.strip():
            blocks.append("\n".join(buf))
            buf = []
    if buf:
        blocks.append("\n".join(buf))
    chunks: list[str] = []
    cur = ""
    for block in blocks:
        if cur and len(cur) + len(block) > size:
            chunks.append(cur.strip())
            cur = ""
        cur += block + "\n"
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


# -- règles d'affichage (mêmes clés que Hermes, agent/skill_utils.py) ----------------

#: Conditions de ``metadata.hermes`` que Hermes applique avant de proposer un skill.
CONDITION_KEYS = ("requires_toolsets", "requires_tools", "fallback_for_toolsets",
                  "fallback_for_tools", "session_platforms")
#: Systèmes de ``platforms:`` (frontmatter) -> préfixe de ``sys.platform``.
_OS_MAP = {"macos": "darwin", "mac": "darwin", "osx": "darwin", "linux": "linux",
           "windows": "win32", "win": "win32"}


def skill_visibility(frontmatter: dict[str, Any]) -> dict[str, list[str]]:
    """Règles d'affichage d'un skill, listes vides omises."""
    metadata = frontmatter.get("metadata") if isinstance(frontmatter.get("metadata"), dict) else {}
    hermes = metadata.get("hermes") if isinstance(metadata.get("hermes"), dict) else {}
    out = {"platforms": [p.lower() for p in _as_list(frontmatter.get("platforms"))]}
    for key in CONDITION_KEYS:
        out[key] = _as_list(hermes.get(key))
    return {k: v for k, v in out.items() if v}


def os_matches(platforms: list[str]) -> bool:
    """Vrai si le skill est fait pour le système de cette machine (liste vide : tous)."""
    if not platforms:
        return True
    return any(sys.platform.startswith(_OS_MAP.get(p, p)) for p in platforms)


def channel_matches(session_platforms: list[str], platform: Optional[str]) -> bool:
    """Vrai si le skill vaut pour ce canal ; plateforme inconnue : vrai, comme Hermes."""
    if not session_platforms or not platform:
        return True
    return platform.strip().lower() in {p.lower() for p in session_platforms}


def visibility_notes(visibility: dict[str, list[str]]) -> list[str]:
    """Conditions d'outils, signalées à l'agent qui connaît ses propres outils."""
    notes = []
    if visibility.get("requires_toolsets"):
        notes.append("requires toolsets: " + ", ".join(visibility["requires_toolsets"]))
    if visibility.get("requires_tools"):
        notes.append("requires tools: " + ", ".join(visibility["requires_tools"]))
    if visibility.get("fallback_for_toolsets"):
        notes.append("fallback, not offered when these toolsets are enabled: "
                     + ", ".join(visibility["fallback_for_toolsets"]))
    if visibility.get("fallback_for_tools"):
        notes.append("fallback, not offered when these tools exist: "
                     + ", ".join(visibility["fallback_for_tools"]))
    return notes


def parse_skill(
    skill_md: Path,
    *,
    root: Path,
    annexes: Iterable[Path] = (),
    chunk_size: int = 1500,
) -> ParsedSkillDocs:
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    fm, body = _parse_frontmatter(text)
    skill_dir = skill_md.parent
    name = str(fm.get("name") or skill_dir.name).strip()
    try:
        rel = skill_dir.relative_to(root)
        category = rel.parts[0] if len(rel.parts) > 1 else ""
    except ValueError:
        category = ""
    metadata = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    meta = metadata.get("hermes") if isinstance(metadata.get("hermes"), dict) else {}
    tags = _as_list(meta.get("tags") or fm.get("tags"))
    related = _as_list(meta.get("related_skills") or fm.get("related_skills"))
    description = str(fm.get("description") or "").strip()
    parsed = ParsedSkillDocs(
        name=name,
        category=category,
        description=description,
        tags=tags,
        related=related,
        version=str(fm.get("version") or ""),
        visibility=skill_visibility(fm),
    )
    summary = "\n".join(
        p for p in (description, "Tags : " + ", ".join(tags) if tags else "",
                    "Skills liés : " + ", ".join(related) if related else "") if p
    )
    parsed.docs.append(SkillDoc("summary", "", summary or name, str(skill_md)))
    for heading, section in _split_sections(body):
        for part in _chunk(section, chunk_size):
            parsed.docs.append(SkillDoc("section", heading, part, str(skill_md)))
    for annex in annexes:
        try:
            annex_text = annex.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel_name = str(annex.relative_to(skill_dir))
        _fm, annex_body = _parse_frontmatter(annex_text)
        for heading, section in _split_sections(annex_body) or [("", annex_body.strip())]:
            label = f"{rel_name} > {heading}" if heading else rel_name
            for part in _chunk(section, chunk_size):
                if part:
                    parsed.docs.append(SkillDoc("reference", label, part, str(annex)))
    return parsed


# -- index ----------------------------------------------------------------------


def _schema():
    from whoosh.analysis import CharsetFilter, StandardAnalyzer
    from whoosh.fields import ID, KEYWORD, STORED, TEXT, Schema
    from whoosh.support.charset import accent_map

    analyzer = StandardAnalyzer() | CharsetFilter(accent_map)
    return Schema(
        doc_id=ID(stored=True, unique=True),
        skill=ID(stored=True),
        category=ID(stored=True),
        kind=ID(stored=True),
        path=ID(stored=True),
        name=TEXT(stored=True, analyzer=analyzer, field_boost=4.0),
        description=TEXT(stored=True, analyzer=analyzer, field_boost=3.0),
        tags=KEYWORD(stored=True, commas=True, lowercase=True, scorable=True, field_boost=3.0),
        heading=TEXT(stored=True, analyzer=analyzer, field_boost=2.0),
        content=TEXT(stored=True, analyzer=analyzer),
        related=STORED(),
        version=STORED(),
    )


class SkillsIndex:
    """Index whoosh-ng des skills, avec scan incrémental."""

    SEARCH_FIELDS = ["name", "description", "tags", "heading", "content"]

    def __init__(
        self,
        index_dir: Path,
        skills_dirs: Callable[[], list[Path]],
        *,
        disabled: Callable[..., set[str]] = default_disabled_skills,
        max_file_kb: int = 256,
        chunk_size: int = 1500,
    ) -> None:
        from whoosh.index import create_in, exists_in, open_dir

        self.index_dir = Path(index_dir)
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self._skills_dirs = skills_dirs
        self._disabled = disabled
        self._max_bytes = max(1, int(max_file_kb)) * 1024
        self._chunk_size = chunk_size
        self._manifest_path = self.index_dir / "manifest.json"
        if exists_in(str(self.index_dir)):
            self._ix = open_dir(str(self.index_dir))
        else:
            self._ix = create_in(str(self.index_dir), _schema())
        self._manifest: dict[str, Any] = self._load_manifest()

    # -- manifeste --

    def _load_manifest(self) -> dict[str, Any]:
        try:
            data = json.loads(self._manifest_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_manifest(self) -> None:
        tmp = self._manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._manifest, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._manifest_path)

    # -- découverte --

    def _discover(self) -> dict[str, dict[str, Any]]:
        """``{nom_du_dossier_skill: {root, skill_md, files: {chemin: [mtime_ns, taille]}}}``.

        La clé est le chemin du dossier ; le premier répertoire racine gagne en
        cas de doublon de nom (même précédence que Hermes : local d'abord).
        """
        found: dict[str, dict[str, Any]] = {}
        for root in self._skills_dirs():
            root = Path(root)
            if not root.is_dir():
                continue
            for skill_md in sorted(root.rglob("SKILL.md")):
                if _is_excluded(skill_md, root):
                    continue
                skill_dir = skill_md.parent
                files = {str(skill_md): self._stamp(skill_md)}
                for annex in sorted(skill_dir.rglob("*")):
                    if (
                        annex.suffix.lower() not in _ANNEX_SUFFIXES
                        or annex.name == "SKILL.md"
                        or not annex.is_file()
                        or not _EXCLUDED_SKILL_DIRS.isdisjoint(annex.relative_to(skill_dir).parts)
                        or self._inside_nested_skill(annex, skill_dir)
                    ):
                        continue
                    stamp = self._stamp(annex)
                    if stamp[1] <= self._max_bytes:
                        files[str(annex)] = stamp
                found.setdefault(
                    str(skill_dir), {"root": str(root), "skill_md": str(skill_md), "files": files}
                )
        return found

    @staticmethod
    def _stamp(path: Path) -> list[int]:
        st = path.stat()
        return [st.st_mtime_ns, st.st_size]

    @staticmethod
    def _inside_nested_skill(path: Path, skill_dir: Path) -> bool:
        parent = path.parent
        while parent != skill_dir and skill_dir in parent.parents:
            if (parent / "SKILL.md").exists():
                return True
            parent = parent.parent
        return False

    # -- scan --

    def scan(self, *, full: bool = False, progress: Any = None) -> dict[str, int]:
        """Réindexe les skills nouveaux ou modifiés, retire les disparus.

        ``progress`` (:class:`progress.Progress`) reçoit l'avancement skill par skill.
        """
        current = self._discover()
        previous = {} if full else self._manifest
        # Une entrée sans "visibility" vient d'une version antérieure : on la relit une fois.
        changed = [k for k, v in current.items()
                   if previous.get(k, {}).get("files") != v["files"]
                   or "visibility" not in previous.get(k, {})]
        removed = [k for k in previous if k not in current] if not full else []
        stats = {"skills": len(current), "indexed": 0, "removed": 0, "errors": 0}
        if not changed and not removed and not full:
            return stats

        if progress is not None:
            progress.start(len(changed), unit="skills")
        writer = self._ix.writer()
        try:
            if full:
                for key in list(self._manifest):
                    old = self._manifest[key].get("name")
                    if old:
                        writer.delete_by_term("skill", old)
            for key in removed:
                old = self._manifest.pop(key, {}).get("name")
                if old:
                    writer.delete_by_term("skill", old)
                    stats["removed"] += 1
            for key in changed:
                entry = current[key]
                if progress is not None:
                    progress.step(current=Path(entry["skill_md"]).parent.name)
                old_name = self._manifest.get(key, {}).get("name")
                if old_name:
                    writer.delete_by_term("skill", old_name)
                try:
                    annexes = [Path(p) for p in entry["files"] if p != entry["skill_md"]]
                    parsed = parse_skill(
                        Path(entry["skill_md"]),
                        root=Path(entry["root"]),
                        annexes=annexes,
                        chunk_size=self._chunk_size,
                    )
                except Exception as exc:
                    logger.warning("whoosh-memory: skill illisible %s: %s", entry["skill_md"], exc)
                    stats["errors"] += 1
                    continue
                writer.delete_by_term("skill", parsed.name)
                for n, doc in enumerate(parsed.docs):
                    writer.add_document(
                        doc_id=f"skill:{parsed.name}#{n}",
                        skill=parsed.name,
                        category=parsed.category,
                        kind=doc.kind,
                        path=doc.path,
                        name=parsed.name.replace("-", " ").replace("_", " "),
                        description=parsed.description,
                        tags=",".join(parsed.tags),
                        heading=doc.heading,
                        content=doc.content,
                        related=parsed.related,
                        version=parsed.version,
                    )
                self._manifest[key] = {"name": parsed.name, "files": entry["files"],
                                       "visibility": parsed.visibility}
                stats["indexed"] += 1
            if full:
                self._manifest = {k: v for k, v in self._manifest.items() if k in current}
            writer.commit()
        except Exception as exc:
            writer.cancel()
            if progress is not None:
                progress.fail(str(exc))
            raise
        self._save_manifest()
        if progress is not None:
            progress.finish(stats)
        return stats

    # -- recherche --

    def _visibility(self) -> dict[str, dict[str, list[str]]]:
        return {v["name"]: v.get("visibility") or {} for v in self._manifest.values()
                if v.get("name")}

    def hidden_skills(self, platform: Optional[str] = None) -> set[str]:
        """Skills que Hermes ne proposerait pas ici : désactivés (globalement ou pour ce canal),
        faits pour un autre système ou pour d'autres canaux."""
        hidden = set(self._disabled_for(platform))
        for name, vis in self._visibility().items():
            if not os_matches(vis.get("platforms", [])) or not channel_matches(
                    vis.get("session_platforms", []), platform):
                hidden.add(name)
        return hidden

    def _disabled_for(self, platform: Optional[str]) -> set[str]:
        try:
            return set(self._disabled(platform) or set())
        except TypeError:  # fonction fournie sans paramètre de plateforme
            return set(self._disabled() or set())

    def search(
        self, query: str, *, limit: int = 5, category: Optional[str] = None,
        platform: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        from whoosh.qparser import MultifieldParser, OrGroup
        from whoosh.query import And, Or, Term

        query = (query or "").strip()
        if not query:
            return []
        parser = MultifieldParser(self.SEARCH_FIELDS, self._ix.schema, group=OrGroup.factory(0.9))
        q = parser.parse(natural_query(query))
        if category:
            q = And([q, Term("category", category)])
        hidden = self.hidden_skills(platform)
        mask = Or([Term("skill", name) for name in hidden]) if hidden else None
        visibility = self._visibility()
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        with self._ix.searcher() as searcher:
            results = searcher.search(q, limit=max(limit * 8, 20), mask=mask)
            for result in results:
                hit = result.fields()
                skill = hit["skill"]
                if skill in seen:
                    continue  # meilleure section seulement, une entrée par skill
                seen.add(skill)
                snippet = result.highlights("content", top=2) or hit.get("content", "")[:300]
                out.append(
                    {
                        "skill": skill,
                        "category": hit.get("category", ""),
                        "description": hit.get("description", ""),
                        "section": hit.get("heading", ""),
                        "kind": hit.get("kind", ""),
                        "path": hit.get("path", ""),
                        "snippet": _TAG_RE.sub("", snippet).strip(),
                        "related": hit.get("related") or [],
                        "score": round(float(result.score), 3),
                    }
                )
                notes = visibility_notes(visibility.get(skill, {}))
                if notes:
                    out[-1]["conditions"] = notes
                if len(out) >= limit:
                    break
        return out

    def stats(self) -> dict[str, Any]:
        with self._ix.searcher() as searcher:
            docs = searcher.doc_count()
        return {"skills": len(self._manifest), "documents": docs}


# -- skills du projet (dossier de travail de la conversation) -------------------------

#: Dossiers de skills d'un projet, comme ``agent.skill_utils.PROJECT_SKILLS_SUBDIRS``.
PROJECT_SKILLS_SUBDIRS = (Path(".hermes") / "skills", Path(".agents") / "skills")
_PROJECT_ROOT_MAX_DEPTH = 64


def current_workspace(explicit: Optional[str] = None) -> Optional[Path]:
    """Dossier de travail de la conversation : ``cwd`` reçu de Hermes à l'initialisation, sinon
    ``agent.runtime_cwd.resolve_agent_cwd()`` (API documentée pour les fournisseurs de mémoire :
    cwd de la session, puis ``terminal.cwd`` du profil, puis dossier de lancement)."""
    if explicit:
        return Path(explicit)
    try:
        from agent.runtime_cwd import resolve_agent_cwd

        return Path(resolve_agent_cwd())
    except Exception:  # Hermes absent (tests) ou ancien
        return None


def find_project_root(start: Optional[Path]) -> Optional[Path]:
    """Ancêtre le plus proche qui contient ``.git`` (le dossier personnel n'est pas un projet),
    comme ``agent.skill_utils.find_project_root``."""
    if start is None:
        return None
    try:
        cur = Path(start).resolve()
        home = Path.home().resolve()
        for _ in range(_PROJECT_ROOT_MAX_DEPTH):
            if (cur / ".git").exists():
                return None if cur == home else cur
            if cur.parent == cur:
                return None
            cur = cur.parent
    except OSError:
        pass
    return None


def active_project(hermes_home: Path, workspace: Optional[Path]) -> Optional[Path]:
    """Racine du projet dont Hermes charge les skills pour cette conversation : découverte active
    (``skills.project_discovery``) et racine listée dans ``skills.trusted_project_dirs``."""
    from .hermes_config import string_list

    cfg = _skills_config(hermes_home)
    if cfg.get("project_discovery") is False:
        return None
    root = find_project_root(workspace)
    if root is None:
        return None
    trusted: set[Path] = set()
    for entry in string_list(cfg.get("trusted_project_dirs")):
        try:
            trusted.add(Path(os.path.expanduser(os.path.expandvars(entry))).resolve())
        except OSError:
            continue
    return root if root in trusted else None


def project_skills_dirs(root: Path, local_skills: Path) -> list[Path]:
    """Dossiers de skills existants d'un projet, hors dossier de skills du profil."""
    try:
        local = local_skills.resolve()
    except OSError:
        local = local_skills
    out: list[Path] = []
    for sub in PROJECT_SKILLS_SUBDIRS:
        cand = root / sub
        try:
            if cand.is_dir() and cand.resolve() != local:
                out.append(cand.resolve())
        except OSError:
            continue
    return out


class ProjectSkills:
    """Un index de skills par projet approuvé, sous ``<base>/<empreinte de la racine>``, mis à
    jour à la demande (au plus toutes les ``interval`` secondes)."""

    def __init__(self, base_dir: Path, local_skills: Path, *,
                 disabled: Callable[..., set[str]] = default_disabled_skills,
                 interval: float = 5.0, **index_kwargs: Any) -> None:
        self.base_dir = Path(base_dir)
        self.local_skills = Path(local_skills)
        self._disabled = disabled
        self._interval = interval
        self._kwargs = index_kwargs
        self._indexes: dict[Path, SkillsIndex] = {}
        self._checked: dict[Path, float] = {}

    def index_for(self, root: Path, *, refresh: bool = True) -> Optional[SkillsIndex]:
        """Index du projet ; ``None`` s'il n'a aucun dossier de skills. ``refresh=False`` (hors
        session principale) : seulement un index déjà construit."""
        import hashlib
        import time

        dirs = project_skills_dirs(root, self.local_skills)
        if not dirs:
            return None
        key = hashlib.sha256(str(root).encode()).hexdigest()[:12]
        index_dir = self.base_dir / key
        if root not in self._indexes:
            if not refresh and not index_dir.exists():
                return None
            self._indexes[root] = SkillsIndex(index_dir, lambda: dirs, disabled=self._disabled,
                                              **self._kwargs)
        index = self._indexes[root]
        now = time.monotonic()
        if refresh and now - self._checked.get(root, -1e9) >= self._interval:
            index.scan()
            self._checked[root] = now
        return index


def search_with_project(profile: Optional[SkillsIndex], project: Optional[SkillsIndex],
                        query: str, *, limit: int = 5, project_root: Optional[Path] = None,
                        **kwargs: Any) -> list[dict[str, Any]]:
    """Résultats du projet et du profil, entrelacés en commençant par le projet (les scores de
    deux index ne se comparent pas). Un skill du projet masque celui du profil qui porte le même
    nom, comme dans Hermes. Chaque résultat porte ``source`` (``project`` | ``profile``)."""
    lists: list[list[dict[str, Any]]] = []
    for source, index in (("project", project), ("profile", profile)):
        items = index.search(query, limit=limit, **kwargs) if index is not None else []
        for item in items:
            item["source"] = source
            if source == "project" and project_root is not None:
                item["project"] = str(project_root)
        lists.append(items)
    project_names = {item["skill"] for item in lists[0]}
    lists[1] = [item for item in lists[1] if item["skill"] not in project_names]
    out: list[dict[str, Any]] = []
    for pair in zip(*[lst + [None] * (limit - len(lst)) for lst in lists]):
        out.extend(item for item in pair if item is not None)
    return out[:limit]
