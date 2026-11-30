"""Configuration commune des tests.

Les tests du fournisseur s'exécutent contre le VRAI contrat Hermes :
``agent/memory_provider.py`` du dépôt NousResearch/hermes-agent (module
100 % bibliothèque standard). La CI le récupère dans ``.hermes-contract/``.
En local : ``HERMES_CONTRACT_DIR=/chemin/contenant/agent pytest``.
Sans contrat disponible, les tests du fournisseur sont ignorés (skip).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_contract = os.environ.get("HERMES_CONTRACT_DIR") or str(ROOT / ".hermes-contract")
if Path(_contract, "agent", "memory_provider.py").is_file():
    sys.path.insert(0, _contract)


def load_plugin_like_hermes():
    """Charge la racine du dépôt comme Hermes charge un plugin répertoire : un package au
    nom synthétique, imports relatifs compris."""
    import importlib.util
    import types

    sys.modules.setdefault("hermes_user_plugins", types.ModuleType("hermes_user_plugins"))
    sys.modules["hermes_user_plugins"].__path__ = []
    name = "hermes_user_plugins.whoosh_memory__source_conftest"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


import pytest  # noqa: E402


@pytest.fixture(scope="session")
def plugin():
    pytest.importorskip("agent.memory_provider")
    return load_plugin_like_hermes()
