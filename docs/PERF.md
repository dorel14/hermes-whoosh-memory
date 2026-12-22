# Mesures de performance

Coût des nouveautés de la SPEC v0.17 sur le rappel automatique (`prefetch`, avant chaque tour).
Script et conditions indiqués pour chaque mesure ; à refaire sur la machine Hermes.

## Phase B — synonymes (`query_expansion: synonyms`)

Conditions : index mémoire de 3 000 documents (60 mots chacun), requêtes de 3 à 5 mots, `top_k=9`
(comme le prefetch avec `prefetch_top_k=3`), dictionnaires fournis `fr` + `en` (≈ 260 entrées),
60 recherches par cas, conteneur 2 vCPU, whoosh-ng 7.2.0.

| Cas | Médiane | p95 |
|---|---|---|
| sans expansion | 37,2 ms | 54,4 ms |
| synonymes | 36,8 ms | 57,6 ms |

- Surcoût médian : **inférieur à 1 ms** (dans le bruit), sous l'objectif de 10 ms.
- Première recherche après un démarrage ou un changement de dictionnaire : ≈ 20 ms de plus, le temps
  de passer le dictionnaire par l'analyseur du champ (gardé en cache ensuite).
- Le PRF (`synonyms+prf`) n'est jamais appliqué au prefetch.
