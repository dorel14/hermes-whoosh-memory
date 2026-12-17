# Contrat whoosh-ng (v0.17)

API de whoosh-ng utilisées par le plugin, vérifiées dans le source **7.0.1** (PyPI). Même principe
que `HERMES_CONTRACT.md` : chaque API est citée avant d'être utilisée. Complété phase par phase
(SPEC v0.17, `specs/SPEC-v0.17-whoosh-ng-7.md` dans le projet).

## 1. Phase A — migration vers 7.0.1

### Dépendance

`whoosh-ng>=7.0.1,<8` (`pyproject.toml`). Les vecteurs restent optionnels : `whoosh_modern` et
`numpy` (extra `vector`) ; sans eux, BM25 pur comme avant. La CI installe `whoosh-ng[vector]` pour
couvrir les deux chemins.

### Index existants

Un dossier Hermes rempli par la v0.16 sous whoosh-ng 5.4 (`tests/fixtures/legacy_home_v016`,
fabriqué par `tests/fixtures/make_legacy_home.py`) s'ouvre, se cherche et s'écrit sans
reconstruction : mémoire, veille (mise à jour en place d'une fiche, sans doublon), fiches,
documents, photos (`tests/test_legacy_indexes.py`).

### Requêtes à score constant

7.0 : `Prefix`, `Wildcard`, `Regex` et `FuzzyTerm` sont classés par pertinence
(`constantscore=False` par défaut). Le plugin n'en construit qu'un : le filtre de date par
préfixe (`where={"date": "2026-11"}`, `collections._field_filter`), passé en
`Prefix(..., constantscore=True)` parce qu'un filtre ne doit pas changer l'ordre. Les préfixes et
jokers tapés dans une requête (`chat*`) sont analysés par `QueryParser` et suivent le nouveau
classement, ce qui est voulu.

### Champ `VECTOR`

- `whoosh_modern.fields.vector.VECTOR(stored=True, dimension=None, dtype="float32",
  normalized=False)`.
- `VectorSearcher.search` calcule un produit scalaire et suppose des vecteurs normalisés
  (docstring : « Assumes vectors were L2-normalized at index time (normalized=True) »).
- Le plugin déclare `normalized=True` pour les nouveaux index (`search._make_schema`,
  `schema.get_schema`) et normalise **toujours** (`embeddings.l2_normalize`) avant d'écrire
  (`search._Index.add`, `indexer`) et avant de chercher (`search_vector`, `search_hybrid`), même si
  `embedding_normalize` est désactivé. Les index existants (5.4, sans le drapeau) ne sont pas
  reconstruits : leurs vecteurs étaient normalisés par défaut.

### Défaut de whoosh-ng 7.0.1 : index vectoriel non rouvrable

`whoosh_modern.columns.vector_column.VectorColumn.__init__` garde la classe
`numpy.float32` (ou `float16`) dans `self._np_dtype`, qui est enregistrée avec le schéma.
`whoosh.util.safe_pickle` n'autorise de `numpy` que `ndarray` et `dtype` : **tout index créé
en 7.0.1 avec un champ `VECTOR` lève `UnsafePickleError` à la réouverture.** Le plugin retombait
alors en BM25 pur sans le dire.

Correctif local (`search._allow_vector_dtypes`, appelé quand les vecteurs sont disponibles) :
ajoute seulement `numpy.float32` et `numpy.float16` (des constructeurs de nombres) à la liste
autorisée de `safe_pickle._SAFE_GLOBALS`, sans désactiver la vérification. Sans effet si
whoosh-ng les autorise déjà. **À retirer** quand whoosh-ng corrigera `VectorColumn` (ne pas
enregistrer la classe numpy, la retrouver depuis `dtype` au chargement) ; la dépendance minimale
passera alors à cette version. Test : `tests/test_vectors_ng7.py`.

### Écritures : `BatchIndexWriter` non retenu

La SPEC proposait `BatchIndexWriter.update_document` / `delete_document` pour la fiche de veille,
`whoosh_forget` et le retrait d'une photo. Vérifié dans `whoosh_modern/indexing/batch_writer.py` :

- il ouvre le même `index.writer(...)` que le plugin et appelle les mêmes `update_document` /
  `delete_by_term` ;
- `delete_document` ne supprime que par le champ `unique` : `whoosh_forget(path=…)` et le retrait
  d'une photo suppriment par `path` (plusieurs documents), ce qu'il ne fait pas ;
- `add_document` / `update_document` **retirent sans le dire** les champs absents du schéma
  (`_filter_doc`), là où le writer du cœur lève une erreur.

Il n'apporte ni fonction ni gain pour des écritures unitaires, et il ajoute un risque (perte
silencieuse de champs). Le plugin garde le writer du cœur (`ix.writer(timeout=…, delay=…)`),
inchangé en 7.0.1. `BatchIndexWriter` sera reconsidéré pour le rattrapage des vecteurs par lots
(phase D).

### Modules supprimés en 6.0

`whoosh.support.pyparsing`, `whoosh.support.bitvector`, `whoosh.automata.reg`, anciens modules
`filedb` : aucun n'est importé par le plugin (vérifié par `grep`). `whoosh.support.charset`
(`accent_map`) existe toujours en 7.0.1.
