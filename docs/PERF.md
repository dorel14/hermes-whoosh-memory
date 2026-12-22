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

## Phase C — rappel unifié (`recall_mode: unified`)

Conditions : 1 500 notes en mémoire, une collection `recall` de 200 fiches, une collection de
veille de 200 fiches avec rappel automatique, requêtes de 3 à 7 mots, 45 prefetch par mode,
conteneur 2 vCPU, whoosh-ng 7.2.0.

| Mode | Médiane | p95 |
|---|---|---|
| `blocks` | 71,5 ms | 105,9 ms |
| `unified` | 90,7 ms | 127,4 ms |

- Surcoût ≈ 20 ms : le mode unifié prépare plus de candidats par source (deux fois
  `prefetch_top_k` souvenirs) pour que la fusion ait le choix.
