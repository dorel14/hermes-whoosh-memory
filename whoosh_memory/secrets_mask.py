"""Masquage des secrets dans le texte des documents indexés par les collections.

Hermes masque déjà les secrets de ce qu'il transmet au fournisseur de mémoire : tours de
conversation, arguments des outils, écritures de MEMORY.md (``_redact_for_provider``). Les
documents lus par une collection ne passent pas par lui : un ``notes.md`` ou un script qui contient
une clé d'API serait indexé tel quel, puis rappelé dans le contexte de l'agent. Ce module masque
les formes de secrets les plus courantes avant l'indexation (réglage ``redact_secrets``).
"""

from __future__ import annotations

import re

__all__ = ["MASK", "mask_secrets"]

MASK = "[secret masqué]"

_PATTERNS: list[re.Pattern[str]] = [
    # Blocs de clé privée (PEM, OpenSSH).
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    # Jetons à préfixe connu.
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),  # AWS
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b"),  # GitHub
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"),  # GitLab
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}\b"),  # OpenAI, Anthropic
    re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}\b"),  # Slack
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),  # Google
    re.compile(r"\b\d{8,10}:AA[0-9A-Za-z_\-]{33}\b"),  # bot Telegram
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),  # JWT
    # En-tête d'authentification.
    re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=\-]{20,}"),
    # Identifiants dans une URL : scheme://user:motdepasse@hôte
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
]

#: ``password = valeur``, ``API_KEY: valeur``… : seule la valeur est masquée.
_ASSIGN = re.compile(
    r"(?im)\b((?:[A-Z0-9_]*_)?(?:pass(?:word|wd)?|mot[ _-]?de[ _-]?passe|secret|token|api[_-]?key"
    r"|access[_-]?key|private[_-]?key|client[_-]?secret)[A-Z0-9_]*\b\s*[:=]\s*)"
    r"([\"']?)([^\s\"'#,;]{6,})\2"
)


def mask_secrets(text: str) -> tuple[str, int]:
    """Texte avec les secrets reconnus remplacés par :data:`MASK`, et le nombre de secrets."""
    if not text:
        return text, 0
    count = 0
    for pattern in _PATTERNS:
        text, n = pattern.subn(MASK, text)
        count += n

    def assign(m: re.Match[str]) -> str:
        nonlocal count
        if m.group(3) == MASK or MASK in m.group(3):
            return m.group(0)
        count += 1
        return f"{m.group(1)}{m.group(2)}{MASK}{m.group(2)}"

    text = _ASSIGN.sub(assign, text)
    return text, count
