"""Appels HTTP sortants sans suivi des redirections.

``urllib.request.urlopen`` suit les redirections 301/302/303/307/308 et renvoie les en-têtes de
la requête d'origine, ``Authorization`` compris, au nouvel hôte : un point d'accès qui redirige
pourrait ainsi récupérer le jeton du modèle de vision. Les API appelées ici
(``/chat/completions``, ``/api/embeddings``) ne redirigent pas en fonctionnement normal : toute
redirection est refusée, avec un message qui donne l'adresse proposée pour que l'utilisateur
corrige son URL.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from typing import Any


class RedirectRefused(urllib.error.HTTPError):
    """Le serveur a répondu par une redirection, que le plugin ne suit pas."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> None:
        raise RedirectRefused(
            req.full_url, code,
            f"redirection refusée vers {newurl} : indiquer directement cette adresse",
            headers, fp,
        )


_OPENER = urllib.request.build_opener(_NoRedirect)


def open_url(request: urllib.request.Request, *, timeout: float) -> Any:
    """``urlopen`` sans suivi des redirections (lève :class:`RedirectRefused`)."""
    return _OPENER.open(request, timeout=timeout)
