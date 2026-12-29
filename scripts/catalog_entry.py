#!/usr/bin/env python3
"""Rend l'entrée du catalogue Hermes (``.github/catalog/whoosh-memory.yaml``) pour une release.

Usage :
    python scripts/catalog_entry.py --sha <40 hex> --version 0.12.0 [--out fichier.yaml]
    python scripts/catalog_entry.py --check     # le modèle suit plugin.yaml (version, outils)

Le modèle garde les commentaires d'en-tête pour ce dépôt ; ils sont retirés de l'entrée publiée.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / ".github" / "catalog" / "whoosh-memory.yaml"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


def render(sha: str, version: str) -> str:
    if not SHA_RE.match(sha):
        raise ValueError(f"sha invalide (40 caractères hexadécimaux attendus) : {sha!r}")
    if not VERSION_RE.match(version):
        raise ValueError(f"version invalide : {version!r}")
    lines = [line for line in TEMPLATE.read_text(encoding="utf-8").splitlines()
             if not line.startswith("#")]
    return "\n".join(lines).replace("{sha}", sha).replace("{version}", version).strip() + "\n"


def check() -> list[str]:
    """Écarts entre le modèle et plugin.yaml (outils déclarés, plancher de Hermes)."""
    import yaml

    manifest = yaml.safe_load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    entry = yaml.safe_load(render("0" * 40, "0.0.0"))
    problems = []
    declared = sorted(manifest.get("provides_tools") or [])
    if sorted(entry["capabilities"]["provides_tools"]) != declared:
        problems.append("capabilities.provides_tools diffère de provides_tools de plugin.yaml")
    if sorted(entry["capabilities"].get("provides_hooks") or []) != sorted(
            manifest.get("provides_hooks") or []):
        problems.append("capabilities.provides_hooks diffère de provides_hooks de plugin.yaml")
    if entry.get("requires_hermes") != manifest.get("requires_hermes"):
        problems.append("requires_hermes diffère de plugin.yaml")
    if entry.get("name") != manifest.get("name"):
        problems.append("name diffère de plugin.yaml")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sha")
    parser.add_argument("--version")
    parser.add_argument("--out")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        problems = check()
        print("\n".join(problems) or "modèle d'entrée cohérent avec plugin.yaml")
        return 1 if problems else 0
    if not (args.sha and args.version):
        parser.error("--sha et --version sont obligatoires")
    text = render(args.sha, args.version)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
