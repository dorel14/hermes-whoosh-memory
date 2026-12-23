# Contrat whoosh-ng (v0.17)

API de whoosh-ng utilisées par le plugin, vérifiées dans le source **7.0.1**, revues pour **7.2.0** (PyPI). Même principe
que `HERMES_CONTRACT.md` : chaque API est citée avant d'être utilisée. Complété phase par phase
(SPEC v0.17, `specs/SPEC-v0.17-whoosh-ng-7.md` dans le projet).

## 1. Phase A — migration vers 7.0.1

### Dépendance

`whoosh-ng>=7.0.1,<8` (`pyproject.toml`, relevé à 7.1.0, voir plus bas). Les vecteurs restent optionnels : `whoosh_modern` et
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

### Index vectoriels : rouvrables depuis 7.1.0

whoosh-ng 7.0.1 enregistrait `numpy.float32` dans le schéma d'un champ `VECTOR`, que son chargeur
restreint refusait ensuite (dorel14/whoosh-ng#572). Corrigé en **7.1.0** (« Reopen indexes with a
VECTOR field under the safe unpickler ») : la dépendance minimale passe à `whoosh-ng>=7.1.0,<8` et
le correctif local `search._allow_vector_dtypes` est retiré. Vérifié : un index créé en 7.0.1 se
rouvre sous 7.2.0 sans correctif. Test : `tests/test_vectors_ng7.py`.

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

## Expansion de requête (SPEC v0.17, phase B)

Module : `whoosh_memory/expansion.py`. API de `whoosh_modern.query_expansion` (vérifiée en 7.2.0) :

- `BaseExpander.expand(terms, *, searcher=None, fieldname=None) -> list[ExpandedTerm]` : ne renvoie
  que les termes ajoutés, poids dans `(0, 1]`.
- `ExpandedTerm(term, weight, source, original)`.
- `PseudoRelevanceFeedbackExpander(top_docs=10, max_terms=5, weight=0.5)` : lance
  `searcher.search(Or(terms), limit=top_docs)` **sans filtre**. Le plugin lui passe un searcher
  enveloppé qui ajoute le filtre de visibilité de la requête : un document caché ne fournit jamais
  de terme.
- `MultiSourceExpander(expanders)` : fusion synonymes + PRF (poids le plus haut gardé).

Écarts avec la spec :

- `DictionaryExpander` n'est pas utilisé : il cherche chaque terme tel quel, sans passer par
  l'analyseur du champ (racines, accents) et sans clé de plusieurs mots. Le plugin a son propre
  `BaseExpander` (`_Compiled`), qui compile le dictionnaire avec l'analyseur du champ cherché.
- `QueryExpander` n'est pas utilisé : il n'ajoute les termes que dans un champ. Le plugin ajoute
  `Term(champ, terme, boost=poids)` dans chaque champ cherché (`MultifieldParser`), autour de la
  requête d'origine : `Or([requête, termes ajoutés])`.

## Rappel unifié (SPEC v0.17, phase C)

`MultiIndexSearcher` et `SearchHub` (`whoosh_modern.searching`) **ne sont pas utilisés** pour le
rappel unifié (piste 2 de la spec, section 3.3) :

- `MultiIndexSearcher.search` envoie la même requête à chaque cible (`_search_one`), sans filtre
  propre à chaque index. Une cible enveloppée pourrait ajouter le filtre de visibilité, mais pas le
  reste du traitement de chaque source : conversation en cours exclue, messages d'autres agents,
  poids des archives, fraîcheur de la veille, synonymes de chaque collection, collections privées.
- Le plugin cherche donc chaque source avec son code existant, puis fusionne avec **la formule de
  `MultiIndexSearcher._fuse`** en mode `rrf` : `poids / (rrf_k + rang + 1)`, `rrf_k = 60`, égalités
  départagées par nom de source puis rang. La fusion ne voit que des résultats déjà filtrés.
- L'explication (`explain`) est celle de la fusion (source, rang dans la source, poids, score
  fusionné, score dans la source), pas le détail BM25 de `Searcher.explain`.
