"""Génère les deux interfaces du plugin à partir d'une seule source.

``ui/core.js`` (l'interface) est inséré dans deux enveloppes :

- ``ui/dashboard.js`` -> ``dashboard/dist/index.js`` : onglet de l'ancien dashboard
  (``window.__HERMES_PLUGIN_SDK__``) ;
- ``ui/desktop.js`` -> ``desktop/plugin.js`` : page du Webapp et de Hermes Desktop
  (``@hermes/plugin-sdk``).

Aucune dépendance : simple concaténation, pour que les fichiers servis restent lisibles et
relisables tels quels. ``--check`` échoue si un fichier généré n'est pas à jour (CI).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = "/*@@CORE@@*/"
TARGETS = {
    ROOT / "ui" / "dashboard.js": ROOT / "dashboard" / "dist" / "index.js",
    ROOT / "ui" / "desktop.js": ROOT / "desktop" / "plugin.js",
}


def _indent(text: str, prefix: str) -> str:
    return "\n".join(prefix + line if line.strip() else "" for line in text.splitlines())


def render(wrapper: Path) -> str:
    """Contenu généré pour une enveloppe : le cœur remplace la ligne ``/*@@CORE@@*/``."""
    core = (ROOT / "ui" / "core.js").read_text(encoding="utf-8").rstrip("\n")
    out = []
    found = False
    for line in wrapper.read_text(encoding="utf-8").splitlines():
        if line.strip() == MARK:
            prefix = line[: len(line) - len(line.lstrip())]
            out.append(_indent(core, prefix))
            found = True
        else:
            out.append(line)
    if not found:
        raise SystemExit(f"{wrapper}: marqueur {MARK} absent")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="vérifie sans écrire")
    args = parser.parse_args(argv)
    stale = []
    for wrapper, target in TARGETS.items():
        text = render(wrapper)
        current = target.read_text(encoding="utf-8") if target.exists() else None
        if current == text:
            continue
        if args.check:
            stale.append(str(target.relative_to(ROOT)))
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            print(f"écrit : {target.relative_to(ROOT)}")
    if stale:
        print("à régénérer (python scripts/build_ui.py) : " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
