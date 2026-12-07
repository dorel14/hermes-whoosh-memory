#!/usr/bin/env python3
"""Vérifie que les messages de commit suivent Conventional Commits.

python-semantic-release calcule la version à partir de ces messages : ``fix`` → patch,
``feat`` → mineure, ``!`` ou ``BREAKING CHANGE:`` → majeure. Un message mal formé est ignoré,
le changement n'apparaît alors ni dans la version ni dans le CHANGELOG.

Usage :
    python scripts/check_commits.py --file .git/COMMIT_EDITMSG   # hook commit-msg
    python scripts/check_commits.py origin/main..HEAD            # commits d'une branche
    python scripts/check_commits.py --title "feat: titre de PR"  # un titre seul
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

TYPES = ("feat", "fix", "perf", "refactor", "docs", "test", "ci", "build", "chore", "style",
         "revert")
HEADER = re.compile(
    r"^(?P<type>" + "|".join(TYPES) + r")(?:\((?P<scope>[a-z0-9][a-z0-9._/-]*)\))?(?P<bang>!)?: "
    r"(?P<subject>\S.*)$"
)
IGNORED = re.compile(r"^(Merge |Revert \")")
MAX_HEADER = 100

HELP = (
    "Format attendu : <type>(<portée>)?: <résumé>\n"
    f"  types : {', '.join(TYPES)}\n"
    "  ex. : feat(photos): filtre where par intervalle\n"
    "        fix: lecture des réglages vides\n"
    "        feat!: renomme whoosh_search (changement incompatible)\n"
    "  fix → patch, feat → mineure, ! ou « BREAKING CHANGE: » dans le corps → majeure."
)


def check_header(header: str) -> str | None:
    """Erreur lisible, ou ``None`` si l'en-tête est valide (ou ignoré : merge, revert git)."""
    header = header.rstrip()
    if IGNORED.match(header):
        return None
    if header.startswith(("fixup!", "squash!", "amend!")):
        return "commit fixup!/squash! : à fusionner (git rebase -i --autosquash) avant la PR"
    if not HEADER.match(header):
        return "en-tête non conforme"
    if len(header) > MAX_HEADER:
        return f"en-tête trop long ({len(header)} > {MAX_HEADER} caractères)"
    return None


def check_message(message: str) -> str | None:
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    header = next((line for line in lines if line.strip()), "")
    return check_header(header)


def _commits(rev_range: str) -> list[tuple[str, str]]:
    out = subprocess.run(
        ["git", "log", "--format=%H%x00%B%x1e", rev_range],
        check=True, capture_output=True, text=True,
    ).stdout
    commits = []
    for record in out.split("\x1e"):
        record = record.strip("\n")
        if record:
            sha, _, body = record.partition("\x00")
            commits.append((sha[:10], body))
    return commits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("range", nargs="?", help="plage git, ex. origin/main..HEAD")
    parser.add_argument("--file", help="fichier de message (hook commit-msg)")
    parser.add_argument("--title", help="titre à vérifier (titre de PR)")
    args = parser.parse_args(argv)

    failures: list[str] = []
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            error = check_message(fh.read())
        if error:
            failures.append(f"message de commit : {error}")
    if args.title is not None:
        error = check_header(args.title)
        if error:
            failures.append(f"titre « {args.title} » : {error}")
    if args.range:
        for sha, body in _commits(args.range):
            error = check_message(body)
            if error:
                failures.append(f"{sha} « {body.splitlines()[0] if body else ''} » : {error}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        print("\n" + HELP, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
