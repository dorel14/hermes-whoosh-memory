"""Fabrique ``tests/fixtures/legacy_home_v016/`` : un dossier de profil Hermes rempli par
whoosh-memory v0.16 sous whoosh-ng 5.4 (index de mémoire, veille, fiches, documents, photos).

À lancer avec whoosh-ng 5.4 installé, depuis la racine du dépôt :

    HERMES_CONTRACT_DIR=<contrat Hermes> python tests/fixtures/make_legacy_home.py

``tests/test_legacy_indexes.py`` vérifie que la version courante ouvre et cherche ces index
sans reconstruction. Fichiers de confiance (produits ici) : les index whoosh contiennent du pickle.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import conftest  # noqa: E402  (chemins et contrat Hermes)

OUT = Path(__file__).resolve().parent / "legacy_home_v016"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c63f8cfc0500f000484018084a98c21"
    "0000000049454e44ae426082"
)


def main() -> None:
    import whoosh

    assert tuple(whoosh.__version__)[:2] == (5, 4), whoosh.__version__
    if OUT.exists():
        shutil.rmtree(OUT)
    home = OUT / "home"
    docs, photos = home / "docs", home / "photos"
    docs.mkdir(parents=True)
    photos.mkdir()
    (docs / "migration.md").write_text("---\nauteur: David\n---\n# Migration\nBascule de l'ERP "
                                       "vers PostgreSQL en mars.\n", encoding="utf-8")
    for name in ("plage", "cuisine"):
        (photos / f"{name}.png").write_bytes(PNG + name.encode())

    plugin = conftest.load_plugin_like_hermes()
    module = sys.modules[plugin.WhooshMemoryProvider.__module__]

    class Fake:
        name = "openai"

        def describe_raw(self, image, mime, *, prompt, json_schema=None, path=""):
            lieu = "plage" if "plage" in path else "cuisine"
            return json.dumps({"description": f"photo prise en {lieu}", "lieu": lieu,
                               "interieur_exterieur": "extérieur" if lieu == "plage"
                               else "intérieur"}), "fake"

    module.vision.build_backend = lambda *a, **k: Fake()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(home), platform="cli")

    def call(tool, **args):
        out = json.loads(p.handle_tool_call(tool, args))
        assert "error" not in out, (tool, out)
        return out

    p.sync_turn("Mon serveur Proxmox s'appelle optiplex", "Noté : optiplex.", session_id="s1")
    call("whoosh_add", content="Le routeur Xiaomi AX1800 est au grenier.")
    p.shutdown()
    # Collections créées par un agent cron : indexation immédiate (pas de thread de fond).
    p = plugin.WhooshMemoryProvider()
    p.initialize("c1", hermes_home=str(home), platform="cron", agent_context="cron")
    call("whoosh_collections", action="create", name="veille", kind="veille",
         description="Veille IA")
    p._collections.veille("veille").add(url="https://ex.com/a", title="Agents IA",
                                        summary="Nouveaux agents locaux", topics=["ia"])
    call("whoosh_collections", action="create", name="lectures", kind="records",
         description="Livres", template="builtin:lectures")
    call("whoosh_collection_add", collection="lectures", title="Dune",
         fields={"author": "Frank Herbert", "status": "read"})
    call("whoosh_collections", action="create", name="docs", description="Documents",
         paths=[str(docs)], schema={"fields": [{"name": "auteur", "type": "text"}]})
    call("whoosh_collections", action="create", name="lina", description="Photos", kind="photos",
         paths=[str(photos)], schema={"fields": [
             {"name": "description", "type": "text"}, {"name": "lieu", "type": "text"},
             {"name": "interieur_exterieur", "type": "choice",
              "values": ["intérieur", "extérieur", "indéterminé"]}]})
    p.shutdown()
    for junk in [*home.rglob("*WRITELOCK"), home / "whoosh-memory" / "runtime.json"]:
        junk.unlink(missing_ok=True)
    shutil.rmtree(home / "whoosh-memory" / "progress", ignore_errors=True)
    # Chemins absolus de cette machine : remplacés par un marqueur, recalé par le test.
    for path in home.rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace(str(home), "@HOME@"), encoding="utf-8")
    print("fixture:", OUT)


if __name__ == "__main__":
    main()
