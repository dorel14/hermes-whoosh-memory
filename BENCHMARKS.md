# Mesures

Chiffres reproductibles du rappel de la mémoire (outil `whoosh_search` et rappel automatique
avant chaque tour). Pour les refaire :

```bash
# contrat Hermes : le dossier qui contient agent/memory_provider.py (la CI le met dans .hermes-contract/)
HERMES_CONTRACT_DIR=/chemin/vers/hermes-agent python scripts/bench.py --corpus en
HERMES_CONTRACT_DIR=/chemin/vers/hermes-agent python scripts/bench.py --corpus fr
python scripts/bench.py --corpus fr --distractors 10000 --out bench/results-fr-10k.json
```

Résultats bruts : `bench/results-*.json`. Version mesurée : whoosh-memory 0.22.0 avec le seuil de pertinence du rappel automatique, whoosh-ng 7.2.0,
Python 3.13, 2 vCPU Intel Xeon 2,3 GHz, sans GPU.

## Méthode

- **Corpus anglais** : celui des mesures publiées d'[ATLAS Memory](https://github.com/MrAryavart/atlas-memory)
  (`scripts/atlas-bench.py`, licence MIT), repris tel quel. Il compte 20 faits cibles, 300 phrases de
  bruit générées (graine fixe) et 10 faits à identifiant, soit 330 documents. Mêmes faits, mêmes
  requêtes, même ordre d'ajout : nos chiffres se comparent directement aux leurs.
- **Corpus français** : traduction du même corpus, faite sans voir les dictionnaires de synonymes
  du plugin pour ne pas l'avantager. Les paraphrases ne partagent presque aucun mot avec le fait,
  comme dans l'original.
- **Chemin mesuré** : le plugin est chargé comme Hermes le charge, sur un profil jetable. Chaque
  document est ajouté par `whoosh_add` et cherché par `whoosh_search`, comme le ferait l'agent.
- **Requêtes** : 50 au total.
  - 20 lexicales : elles reprennent les mots du fait.
  - 20 paraphrases : presque aucun mot commun avec le fait.
  - 10 identifiants : `NET-4471`, `PO-20931`, `HR-07`…
- **Indicateurs de recherche** : rang du fait attendu parmi les 5 premiers résultats, d'où
  Recall@1, Recall@5 et MRR. Les modes comparés sont les valeurs du réglage `query_expansion` :
  `off` (BM25 seul), `synonyms` (le défaut) et `synonyms+prf`.
- **Référence sans requête** : les 5 derniers documents ajoutés.
- **Rappel automatique** (`prefetch`, réglages par défaut) :
  - 20 questions paraphrasées et 20 questions lexicales liées à un fait, plus 20 questions sans
    rapport, chacune dans une nouvelle conversation ;
  - on compte les questions qui reçoivent un bloc de souvenirs et celles où le bon fait est
    dedans ;
  - on mesure aussi la taille du bloc, en jetons estimés à caractères ÷ 4.
- **Coût** : durée d'indexation (un appel `whoosh_add` par document), latence de `whoosh_search`
  (médiane et p95), taille de l'index sur le disque.

## Recherche (`whoosh_search`)

### Corpus anglais (330 documents), comparé aux chiffres publiés d'ATLAS

| mode | Recall@1 | Recall@5 | MRR | lexicale R@1 | paraphrase R@1 | identifiant R@1 | latence p50 / p95 |
|---|---|---|---|---|---|---|---|
| whoosh-memory : BM25 seul | 0,580 | 0,600 | 0,590 | 0,85 | 0,10 | 1,00 | 3,1 / 4,3 ms |
| **whoosh-memory : BM25 + synonymes (défaut)** | **0,600** | **0,620** | **0,610** | 0,85 | 0,15 | 1,00 | 3,7 / 4,8 ms |
| whoosh-memory : BM25 + synonymes + PRF | 0,580 | 0,620 | 0,600 | 0,85 | 0,10 | 1,00 | 7,2 / 11,5 ms |
| référence : 5 derniers ajouts | 0,020 | 0,100 | 0,046 | — | — | — | — |
| *ATLAS publié : fts (BM25 seul)* | *0,580* | *0,660* | *0,609* | *0,90* | *0,05* | *1,00* | — |
| *ATLAS publié : vec (bge-small)* | *0,840* | *0,980* | *0,891* | *0,95* | *0,65* | *1,00* | — |
| *ATLAS publié : hybride (défaut)* | *0,820* | *0,980* | *0,876* | *0,90* | *0,65* | *1,00* | — |

Les lignes en italique sont recopiées du
[BENCHMARKS.md d'ATLAS](https://github.com/MrAryavart/atlas-memory/blob/main/BENCHMARKS.md).
Elles n'ont pas été relancées ici, et ATLAS ne publie pas ses latences.

### Corpus français (330 documents)

| mode | Recall@1 | Recall@5 | MRR | lexicale R@1 | paraphrase R@1 | identifiant R@1 | latence p50 / p95 |
|---|---|---|---|---|---|---|---|
| BM25 seul | 0,640 | 0,720 | 0,666 | 1,00 | 0,10 | 1,00 | 4,9 / 6,1 ms |
| **BM25 + synonymes (défaut)** | **0,700** | **0,760** | **0,718** | 1,00 | 0,25 | 1,00 | 5,3 / 9,0 ms |
| BM25 + synonymes + PRF | 0,700 | 0,720 | 0,704 | 1,00 | 0,25 | 1,00 | 13,7 / 17,0 ms |
| référence : 5 derniers ajouts | 0,020 | 0,100 | 0,046 | — | — | — | — |

### Montée en charge : 10 030 documents (10 000 phrases de bruit)

| corpus | mode | Recall@1 | MRR | latence p50 / p95 | indexation | index |
|---|---|---|---|---|---|---|
| anglais | synonymes (défaut) | 0,600 | 0,610 | 7,7 / 10,8 ms | 77 s (7,7 ms/doc) | 4,7 Mo |
| français | synonymes (défaut) | 0,700 | 0,714 | 15,8 / 41,6 ms | 82 s (8,2 ms/doc) | 4,9 Mo |
| français | synonymes + PRF | 0,700 | 0,715 | 49,2 / 122 ms | — | — |

Le rappel ne bouge pas quand le bruit est multiplié par 33. La latence reste sous 50 ms au p95
en mode par défaut, et le coût d'une recherche est nul : pas de modèle, pas de réseau.

## Rappel automatique avant chaque tour (`prefetch`)

Réglages par défaut, dont le seuil de pertinence `prefetch_min_coverage` (0,3). Un souvenir
n'est injecté que s'il contient au moins 30 % des mots de la question. Chaque mot est pondéré
par sa rareté, et les mots-outils et interrogatifs ne comptent pas.

| mesure | anglais | français | français, avant le seuil |
|---|---|---|---|
| questions paraphrasées : bloc injecté | 4 / 20 | 1 / 20 | 20 / 20 |
| questions paraphrasées : bon fait dans le bloc | 2 / 20 | 1 / 20 | 6 / 20 |
| questions lexicales : bon fait dans le bloc | 15 / 20 | 18 / 20 | 20 / 20 |
| **questions sans rapport : bloc injecté** | **2 / 20** | **0 / 20** | **20 / 20** |
| taille médiane du bloc | ≈ 85 jetons | ≈ 92 jetons | ≈ 147 jetons |

À 10 030 documents : en anglais, 17 / 20 questions lexicales ont le bon fait dans le bloc et
2 / 20 questions sans rapport reçoivent un bloc. En français : 19 / 20 et 0 / 20.

Pour comparaison, la porte « thoughts » d'ATLAS publie 14 / 20 questions avec une réponse,
10 / 14 justes et 0 / 20 réponse sur une question sans rapport. Ce n'est pas tout à fait le même
mécanisme : ATLAS propose une seule pensée, le plugin injecte un bloc de 3 souvenirs au plus.

## Ce que disent ces chiffres

- **Identifiants : 100 %** dans les deux langues, au premier rang. Des codes comme `NET-4471` ou
  `HR-07` sont trouvés tels quels, ce qui manque souvent à une recherche purement vectorielle.
- **Requêtes lexicales : très bon en français** (100 % au premier rang). En anglais, 85 % au premier
  rang et 90 % parmi les 5 premiers. Les deux requêtes absentes des 5 premiers butent sur un
  pluriel ou une conjugaison (« refund processing » ne trouve pas « Refunds are processed »),
  car l'index ne ramène pas les mots à leur racine.
- **Paraphrases : c'est la faiblesse**, comme pour tout BM25 (ATLAS en BM25 seul : 0,05). Les
  synonymes fournis font passer le premier rang de 0,10 à 0,15 en anglais et de 0,10 à 0,25 en
  français, loin d'une recherche par vecteurs (0,65 chez ATLAS). C'est la suite prévue : les
  embeddings (SPEC v0.17, phase D).
- **Le seuil de pertinence règle le rappel automatique en français.** Sans lui, chaque question
  recevait un bloc de souvenirs, même sans rapport (20 / 20, environ 150 jetons par tour pour
  rien), parce qu'un seul mot commun (« sud », « nuit ») suffisait. Avec le seuil :
  - 0 / 20 bloc sur une question sans rapport ;
  - 18 / 20 questions lexicales gardent leur souvenir.

  Le prix : les paraphrases, qui ne partagent presque aucun mot avec le souvenir, ne passent plus
  (1 / 20). Elles avaient rarement le bon fait de toute façon (6 / 20). Les outils de recherche
  de l'agent ne sont pas filtrés.
- **Ce qui n'a pas aidé, mesuré puis écarté :**
  - retirer les mots-outils français de la requête : moins bon classement ;
  - un analyseur français avec racinisation (Snowball) : pas de gain sur ce corpus, et il
    demanderait de reconstruire l'index ;
  - limiter les synonymes à la langue de Hermes : aucun effet ;
  - reclasser les résultats par la part de la question couverte : gain marginal.
- **PRF** (expansion par les premiers résultats) : aucun gain sur ce corpus et une latence
  multipliée par 2 à 3. Le défaut `synonyms` est le bon choix.
- **whoosh-ng 7.3 et 8.0** corrigent un score nul en BM25. Il apparaissait quand un seul mot de
  la requête existe dans l'index : le document était alors classé n'importe où. Ce correctif
  change le classement. Sur le corpus anglais, Recall@1 passe de 0,60 à 0,52 avec whoosh-ng 8.0
  (français inchangé). Ces mesures sont faites avec whoosh-ng 7.2. Le passage à whoosh-ng 8,
  utile pour les embeddings, sera mesuré avec ce même script.

## Pas encore mesuré

- Recherche hybride avec vecteurs : pas encore dans le plugin (phase D).
- Rappel unifié (`recall_mode: unified`) et collections : ce script ne mesure que l'index mémoire.
  Le seuil de pertinence ne s'applique qu'aux souvenirs, pas encore aux fiches de veille et aux
  collections injectées.
- Benchmarks publics d'agents (LongMemEval, LoCoMo, sdebench) : ils demandent une boucle d'agent
  complète, avec un modèle de réponse et un juge.
- Variance sur plusieurs graines et corpus réels : ce corpus est synthétique et court.
