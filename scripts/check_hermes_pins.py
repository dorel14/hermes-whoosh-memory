#!/usr/bin/env python3
"""Vérifie que les dépendances du plugin s'installent sous les versions figées de Hermes.

Hermes (PM) installe les dépendances d'un plugin dans son propre environnement, avec ses
versions exactes (``uv.lock``) qui ne bougent pas pour un plugin : une dépendance qui exclut
la version figée par Hermes fait refuser l'activation du plugin tout entier
(docs Hermes, « Python dependencies » et « Dependency security policy »).

Ce script lit ``pyproject.toml`` du plugin et le ``uv.lock`` de Hermes, puis vérifie :

- chaque dépendance a une borne haute (revue du catalogue de Hermes) ;
- pour chaque paquet que Hermes fige, la version figée satisfait notre contrainte, y compris
  pour les dépendances déclarées par les extras (``whoosh-ng[vector]`` → ``numpy``) ;
- aucune dépendance n'est une URL directe (PM ne les gère pas).

    python scripts/check_hermes_pins.py --lock .hermes-contract/uv.lock
    python scripts/check_hermes_pins.py --lock uv.lock --constraints-out /tmp/hermes-pins.txt
    uv pip compile pyproject.toml -c /tmp/hermes-pins.txt --python-version 3.12 \
        --python-platform x86_64-manylinux_2_31

``--constraints-out`` écrit les versions figées par Hermes (paquets à une seule version dans le
lock) en contraintes ``uv`` : la résolution qui suit est celle que ferait PM pour cette plateforme.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]

#: Dépendances apportées par les extras que nous demandons (``paquet[extra]``), relevées dans
#: leurs métadonnées publiées. À tenir à jour quand une contrainte change en amont.
EXTRA_DEPENDENCIES = {
    ("whoosh-ng", "vector"): ["numpy>=2"],
    ("whoosh-ng", "libembedding"): ["libembedding-ng>=2.1,<3"],
}


def _locked(lock: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for package in lock.get("package", []):
        out.setdefault(canonicalize_name(package["name"]), set()).add(str(package["version"]))
    return out


def check(pyproject: Path, lock_path: Path) -> list[str]:
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    locked = _locked(tomllib.loads(lock_path.read_text(encoding="utf-8")))
    errors: list[str] = []
    declared = [Requirement(spec) for spec in project.get("dependencies", [])]
    requirements = list(declared)
    for req in declared:
        if req.url:
            errors.append(f"{req}: URL directe, PM ne la gère pas")
        if not any(s.operator in ("<", "<=", "==", "~=", "===") for s in req.specifier):
            errors.append(f"{req}: pas de borne haute")
        for extra in sorted(req.extras):
            for spec in EXTRA_DEPENDENCIES.get((canonicalize_name(req.name), extra), []):
                requirements.append(Requirement(spec))
    for req in requirements:
        versions = locked.get(canonicalize_name(req.name), set())
        refused = sorted(v for v in versions if not req.specifier.contains(v, prereleases=True))
        if versions and len(refused) == len(versions):
            errors.append(f"{req.name}{req.specifier}: Hermes fige {', '.join(sorted(versions))}")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lock", required=True, help="uv.lock de Hermes")
    ap.add_argument("--pyproject", default=str(ROOT / "pyproject.toml"))
    ap.add_argument("--constraints-out", default="", help="écrit les versions figées (uv -c)")
    args = ap.parse_args()
    if args.constraints_out:
        locked = _locked(tomllib.loads(Path(args.lock).read_text(encoding="utf-8")))
        lines = [f"{name}=={next(iter(v))}\n" for name, v in sorted(locked.items()) if len(v) == 1
                 and name != "hermes-agent"]
        Path(args.constraints_out).write_text("".join(lines), encoding="utf-8")
    errors = check(Path(args.pyproject), Path(args.lock))
    for line in errors:
        print(f"::error::{line}")
    if not errors:
        print("Dépendances compatibles avec les versions figées de Hermes.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
