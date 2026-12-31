# Mesures

Chiffres reproductibles du rappel de la mémoire (outil `whoosh_search` et rappel automatique
avant chaque tour). Pour les refaire :

```bash
# contrat Hermes : le dossier qui contient agent/memory_provider.py (la CI le met dans .hermes-contract/)
HERMES_CONTRACT_DIR=/chemin/vers/hermes-agent python scripts/bench.py --corpus en
HERMES_CONTRACT_DIR=/chemin/vers/hermes-agent python scripts/bench.py --corpus fr
python scripts/bench.py --corpus fr --distractors 10000 --out bench/results-fr-10k.json
# recherche par le sens (pip install libembedding-ng ; modèle téléchargé au premier usage)
python scripts/bench.py --corpus fr --embedding-provider libembedding \
    --embedding-model multilingual-e5-small --out bench/results-fr-e5.json
```

Résultats bruts : `bench/results-*.json` (`*-e5.json` : avec embeddings). Version mesurée :
- whoosh-memory 0.22.0 avec le seuil de pertinence (#52), la recherche par le sens et les formes
  anglaises des mots (#53) ;
- whoosh-ng 8.0.0 et libembedding-ng 2.1.0 (modèle `intfloat/multilingual-e5-small`, 384
  dimensions, quantifié int8) ;
- Python 3.13, 2 vCPU Intel Xeon 2,3 GHz, sans GPU.

## Méthode

- **Corpus anglais** : celui des mesures publiées d'[ATLAS Memory](https://github.com/MrAryavart/atlas-memory)
  (`scripts/atlas-bench.py`, licence MIT), repris tel quel. Il compte 20 faits cibles, 300 phrases
  de bruit générées (graine fixe) et 10 faits à identifiant, soit 330 documents. Mêmes faits,
  mêmes requêtes, même ordre d'ajout : nos chiffres se comparent directement aux leurs.
- **Corpus français** : traduction du même corpus, faite sans voir les dictionnaires de synonymes
  du plugin pour ne pas l'avantager. Les paraphrases ne partagent presque aucun mot avec le fait,
  comme dans l'original.
- **Chemin mesuré** : le plugin est chargé comme Hermes le charge, sur un profil jetable :
  - chaque document est ajouté par `whoosh_add` et cherché par `whoosh_search`, comme le ferait
    l'agent ;
  - les vecteurs sont calculés par le plugin lui-même, en arrière-plan ;
  - la recherche hybride n'est mesurée qu'une fois tous les documents vectorisés.
- **Requêtes** : 50 au total.
  - 20 lexicales : elles reprennent les mots du fait.
  - 20 paraphrases : presque aucun mot commun avec le fait.
  - 10 identifiants : `NET-4471`, `PO-20931`, `HR-07`…
- **Indicateurs de recherche** : rang du fait attendu parmi les 5 premiers résultats, d'où
  Recall@1, Recall@5 et MRR. Modes comparés :
  - BM25 seul ;
  - BM25 + synonymes (défaut sans embeddings) ;
  - BM25 + synonymes + PRF ;
  - hybride RRF (défaut avec embeddings) ;
  - hybride pondéré.
- **Référence sans requête** : les 5 derniers documents ajoutés.
- **Rappel automatique** (`prefetch`, réglages par défaut) :
  - 20 questions paraphrasées et 20 questions lexicales liées à un fait, plus 20 questions sans
    rapport, chacune dans une nouvelle conversation ;
  - on compte les questions qui reçoivent un bloc de souvenirs et celles où le bon fait est
    dedans ;
  - on mesure aussi la taille du bloc, en jetons estimés à caractères ÷ 4.
- **Coût** :
  - indexation : un appel `whoosh_add` par document, vecteur compris quand les embeddings sont
    actifs ;
  - latence de `whoosh_search`, médiane et p95, avec le calcul du vecteur de la requête ;
  - taille de l'index sur le disque.

## Recherche (`whoosh_search`)

### Corpus anglais (330 documents), comparé aux chiffres publiés d'ATLAS

| mode | Recall@1 | Recall@5 | MRR | lexicale R@1 | paraphrase R@1 | identifiant R@1 | latence p50 / p95 |
|---|---|---|---|---|---|---|---|
| BM25 seul | 0,580 | 0,640 | 0,610 | 0,90 | 0,05 | 1,00 | 12 / 22 ms |
| BM25 + synonymes | 0,600 | 0,660 | 0,630 | 0,90 | 0,10 | 1,00 | 14 / 22 ms |
| BM25 + synonymes + PRF | 0,600 | 0,660 | 0,630 | 0,90 | 0,10 | 1,00 | 22 / 28 ms |
| **hybride RRF, e5-small (défaut avec embeddings)** | **0,760** | **0,840** | **0,789** | 0,95 | 0,45 | 1,00 | 20 / 24 ms |
| hybride pondéré (α 0,65), e5-small | 0,700 | 0,840 | 0,758 | 0,90 | 0,35 | 1,00 | 20 / 28 ms |
| référence : 5 derniers ajouts | 0,020 | 0,100 | 0,046 | — | — | — | — |
| *ATLAS publié : fts (BM25 seul)* | *0,580* | *0,660* | *0,609* | *0,90* | *0,05* | *1,00* | — |
| *ATLAS publié : vec (bge-small-en)* | *0,840* | *0,980* | *0,891* | *0,95* | *0,65* | *1,00* | — |
| *ATLAS publié : hybride (bge-small-en)* | *0,820* | *0,980* | *0,876* | *0,90* | *0,65* | *1,00* | — |

Les lignes en italique sont recopiées du
[BENCHMARKS.md d'ATLAS](https://github.com/MrAryavart/atlas-memory/blob/main/BENCHMARKS.md).
Elles n'ont pas été relancées ici, et ATLAS ne publie pas ses latences. ATLAS utilise un modèle
anglais (bge-small-en). Le plugin utilise par défaut un modèle multilingue de même taille, pour
servir aussi le français.

### Corpus français (330 documents)

| mode | Recall@1 | Recall@5 | MRR | lexicale R@1 | paraphrase R@1 | identifiant R@1 | latence p50 / p95 |
|---|---|---|---|---|---|---|---|
| BM25 seul | 0,640 | 0,700 | 0,661 | 1,00 | 0,10 | 1,00 | 6 / 11 ms |
| BM25 + synonymes (défaut sans embeddings) | 0,700 | 0,740 | 0,714 | 1,00 | 0,25 | 1,00 | 7 / 9 ms |
| BM25 + synonymes + PRF | 0,700 | 0,740 | 0,708 | 1,00 | 0,25 | 1,00 | 16 / 30 ms |
| **hybride RRF, e5-small (défaut avec embeddings)** | **0,760** | **0,860** | **0,800** | 1,00 | 0,40 | 1,00 | 23 / 31 ms |
| hybride pondéré (α 0,65), e5-small | 0,720 | 0,820 | 0,767 | 1,00 | 0,30 | 1,00 | 22 / 31 ms |
| référence : 5 derniers ajouts | 0,020 | 0,100 | 0,046 | — | — | — | — |

### Montée en charge : 10 030 documents (10 000 phrases de bruit)

| corpus | mode | Recall@1 | Recall@5 | MRR | latence p50 / p95 | indexation | index |
|---|---|---|---|---|---|---|---|
| anglais | BM25 + synonymes | 0,580 | 0,660 | 0,620 | 15 / 37 ms | 92 s (9 ms/doc) | 4,7 Mo |
| français | BM25 + synonymes | 0,700 | 0,720 | 0,710 | 15 / 41 ms | 91 s (9 ms/doc) | 4,9 Mo |
| français | hybride RRF, e5-small | 0,720 | 0,800 | 0,760 | 42 / 99 ms | 632 s (63 ms/doc) | 20 Mo |

À 10 000 souvenirs, l'hybride garde son avance en Recall@5 (0,80 contre 0,72). Le bruit, 33 fois
plus abondant, gêne davantage les vecteurs que les mots : premier rang 0,72 contre 0,76 à 330
documents. La latence reste sous 100 ms au p95. L'indexation inclut le calcul de chaque vecteur
(environ 55 ms par document sur 2 vCPU), fait en arrière-plan.

## Rappel automatique avant chaque tour (`prefetch`)

Réglages par défaut :
- **Seuil de pertinence par les mots** (`prefetch_min_coverage`, 0,3) : un souvenir n'est injecté
  que s'il contient au moins 30 % des mots de la question. Chaque mot est pondéré par sa rareté ;
  les mots-outils et interrogatifs ne comptent pas.
- **Seuil par le sens**, avec embeddings : un souvenir qui n'atteint pas le seuil par les mots
  passe quand même si la similarité de son vecteur atteint `prefetch_min_similarity` (0,84 pour
  E5).

| mesure | anglais, mots | anglais, hybride | français, mots | français, hybride | français, avant le seuil |
|---|---|---|---|---|---|
| questions paraphrasées : bon fait dans le bloc | 2 / 20 | 4 / 20 | 1 / 20 | **6 / 20** | 6 / 20 |
| questions lexicales : bon fait dans le bloc | 19 / 20 | 20 / 20 | 18 / 20 | 18 / 20 | 20 / 20 |
| **questions sans rapport : bloc injecté** | **2 / 20** | **2 / 20** | **0 / 20** | **0 / 20** | **20 / 20** |
| taille médiane du bloc | ≈ 87 jetons | ≈ 112 jetons | ≈ 92 jetons | ≈ 125 jetons | ≈ 147 jetons |

À 10 030 documents, français hybride : 19 / 20 questions lexicales et 5 / 20 paraphrases ont le
bon fait dans le bloc ; 0 / 20 bloc sur une question sans rapport.

Calibrage du seuil E5, sur le corpus français :
- similarité du bon fait pour les paraphrases trouvées : de 0,816 à 0,857 ;
- meilleure similarité sur une question sans rapport : de 0,768 à 0,833.

Les deux plages se chevauchent : 0,84 garde 0 bloc hors sujet au prix de quelques paraphrases.

Pour comparaison, la porte « thoughts » d'ATLAS publie 14 / 20 questions avec une réponse,
10 / 14 justes et 0 / 20 réponse sur une question sans rapport. Ce n'est pas tout à fait le même
mécanisme : ATLAS propose une seule pensée, le plugin injecte un bloc de 3 souvenirs au plus.

## Ce que disent ces chiffres

- **La recherche par le sens apporte ce qui manquait.** Avec un petit modèle multilingue
  (e5-small, 384 dimensions, CPU) :
  - paraphrases trouvées au premier rang : de 0,25 à 0,40 en français et de 0,10 à 0,45 en
    anglais ;
  - Recall@5 : de 0,74 à 0,86 en français et de 0,66 à 0,84 en anglais ;
  - les requêtes lexicales et les identifiants restent à 95-100 %.

  En anglais, l'hybride approche celui d'ATLAS (0,76 contre 0,82 au premier rang), avec un modèle
  multilingue et non anglais.
- **Identifiants : 100 %** dans tous les modes. Des codes comme `NET-4471` ou `HR-07` sont
  trouvés tels quels, ce qui manque souvent à une recherche purement vectorielle.
- **RRF plutôt que pondéré** : le RRF est meilleur dans les deux langues (premier rang 0,76
  contre 0,70 à 0,72). C'est le défaut.
- **Coût de l'hybride** :
  - environ 10 à 15 ms de plus par recherche (vecteur de la question) à 330 souvenirs, environ
    30 ms à 10 000 ;
  - environ 55 ms par document à l'indexation, en arrière-plan ;
  - environ 1,5 Ko par document sur le disque.
- **Deux défauts de whoosh-ng 8.0.0, corrigés en 8.0.1** (détails dans `docs/WHOOSH_NG_CONTRACT.md`) :
  - `HybridSearcher` relisait tous les documents à chaque recherche (258 ms au p50 à 10 000
    souvenirs) ; environ 4 ms en 8.0.1. Le plugin garde sa propre fusion (42 ms au total, vecteur
    de la question compris) pour réutiliser la matrice des vecteurs d'une recherche à l'autre ;
  - des documents avec et sans vecteur ne pouvaient pas être fusionnés dans un même segment ; le
    contournement du plugin est retiré.
- **Formes anglaises des mots** (`query_variations`, actif quand Hermes est en anglais) : elles
  rattrapent les requêtes lexicales qui butaient sur un pluriel ou une conjugaison (« invoice
  issue date » ne trouvait pas « Invoices are issued »). Lexicale R@1 passe de 0,70 à 0,90 en
  anglais avec whoosh-ng 8. En français, elles font perdre une requête et doublent la latence :
  elles restent désactivées.
- **Le seuil de pertinence règle le rappel automatique en français.** Sans lui, chaque question
  recevait un bloc de souvenirs, même sans rapport (20 / 20, environ 150 jetons par tour pour
  rien), parce qu'un seul mot commun (« sud », « nuit ») suffisait. Avec le seuil, 0 / 20.
  Avec les embeddings, le seuil par le sens laisse passer les paraphrases proches : 6 / 20,
  autant qu'avant le seuil, sans aucun bloc hors sujet.
- **Ce qui n'a pas aidé, mesuré puis écarté :**
  - retirer les mots-outils français de la requête : moins bon classement ;
  - un analyseur français avec racinisation (Snowball) : pas de gain sur ce corpus, et il
    demanderait de reconstruire l'index ;
  - limiter les synonymes à la langue de Hermes : aucun effet ;
  - reclasser par la part de la question couverte : gain marginal ;
  - PRF : aucun gain et une latence multipliée par 2 à 3.

## LongMemEval (S, version nettoyée) : récupération

Données : [LongMemEval](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned),
licence MIT, fichier `longmemeval_s_cleaned.json`. Script : `scripts/bench_longmemeval.py`.

**Méthode.** Pour chaque question, on part d'un profil Hermes neuf. Chaque échange des ~50
sessions de l'historique (248 en moyenne par question) passe par `sync_turn` avec l'identifiant
de sa session, comme Hermes le fait. On cherche ensuite la question avec `whoosh_search`, 20
résultats.

**Mesure.** Elle se fait au niveau des sessions, comme dans l'article :
- *any@k* : au moins une session qui contient la réponse est parmi les k premières sessions
  trouvées ;
- *all@k* : toutes les sessions utiles y sont.

**Périmètre.** Les 30 questions d'abstention sont exclues, et il n'y a **aucun modèle de
réponse** : on mesure la récupération, pas l'exactitude de la réponse finale. Les dates de
l'historique ne sont pas rejouées, donc les filtres de date ne servent pas aux questions
temporelles.

Recherche par les mots (BM25 et synonymes, défaut), **470 questions** :

| Type | n | any@5 | all@5 | all@10 | NDCG@10 |
|---|---|---|---|---|---|
| **Ensemble** | 470 | **0.913** | **0.777** | **0.866** | **0.840** |
| knowledge-update | 72 | 1.000 | 0.944 | 0.972 | 0.942 |
| multi-session | 121 | 0.942 | 0.661 | 0.769 | 0.832 |
| single-session-assistant | 56 | 1.000 | 1.000 | 1.000 | 0.993 |
| single-session-preference | 30 | 0.500 | 0.500 | 0.700 | 0.416 |
| single-session-user | 64 | 0.906 | 0.906 | 0.969 | 0.875 |
| temporal-reasoning | 127 | 0.898 | 0.693 | 0.827 | 0.803 |

any@1 = 0.789, any@10 = 0.962. Recherche : p50 59 ms, p95 124 ms, sur ~250 échanges.
Indexation : 20,5 ms par échange.

Recherche hybride (e5-small), sur un **échantillon de 30 questions** (5 par type) et pour la
même sélection :

| | any@1 | any@5 | all@5 | all@10 | NDCG@10 |
|---|---|---|---|---|---|
| Mots | 0.800 | 0.833 | 0.800 | 0.933 | 0.832 |
| Hybride e5-small | 0.700 | 0.867 | 0.733 | 0.900 | 0.781 |

**Lecture.**
- Les questions de **préférence** sont le point faible, avec la moitié trouvées. Elles sont
  formulées autrement que l'échange d'origine (« quel restaurant me conseilles-tu ? » contre une
  préférence dite en passant). C'est ce que les faits extraits (`facts_extraction`) et le profil
  de l'utilisateur doivent couvrir. Ils ne sont pas mesurés ici, car cela demande un modèle.
- Les questions **multi-sessions** trouvent presque toujours une session utile (0.94), mais
  toutes les sessions seulement deux fois sur trois.
- Sur ces longues conversations en anglais, l'hybride e5-small ne bat pas les mots dans
  l'échantillon. Les échanges sont longs, alors que les vecteurs ne lisent que les 2 000 premiers
  caractères ; et l'échantillon est petit (un écart de 0,03 vaut une question).

Résultats bruts, une ligne par question : `bench/results-longmemeval-s-bm25.json` et
`bench/results-longmemeval-s-e5-sample30.json`.

## Reclassement par cross-encoder (`rerank_model`)

On a relu les 20 premiers candidats avec un cross-encoder local de libembedding-ng, sur le même
corpus et la même machine (2 vCPU, sans GPU), en recherche hybride e5-small. Le modèle note
chaque paire question/passage, et l'ordre suit cette note.

| Modèle | Corpus | R@1 | R@5 | MRR | Paraphrases au 1er rang | Latence p50 |
|---|---|---|---|---|---|---|
| sans reclassement (rappel) | EN | 0.76 | 0.84 | 0.789 | 0.45 | 20 ms |
| `jinaai/jina-reranker-v1-turbo-en-quantized` (38 Mo) | EN | 0.72 | 0.80 | 0.750 | 0.35 | 133 ms |
| `onnx-community/gte-multilingual-reranker-base` (340 Mo, int8) | EN | **0.82** | **0.88** | **0.844** | **0.55** | 294 ms |
| `Horizon-Labs/multilingual-reranker-small` (290 Mo, int8) | EN | **0.82** | 0.84 | 0.827 | **0.55** | 329 ms |
| sans reclassement (rappel) | FR | 0.76 | 0.86 | 0.80 | 0.40 | 20 ms |
| `jinaai/jina-reranker-v1-turbo-en-quantized` | FR | 0.64 | 0.74 | 0.671 | 0.15 | 160 ms |
| `onnx-community/gte-multilingual-reranker-base` | FR | 0.76 | **0.88** | 0.801 | **0.45** | 319 ms |
| `Horizon-Labs/multilingual-reranker-small` | FR | 0.72 | **0.88** | 0.776 | 0.35 | 397 ms |

Les deux rerankers multilingues (licence Apache-2.0) sont mesurés avec whoosh-ng 8.0.4 et
libembedding-ng 2.3.1 (`threads=0` : cœurs physiques), Python 3.12, même machine. Résultats bruts :
`bench/results-{en,fr}-e5-rerank-{jina-turbo,gte-multilingual,horizon-small}.json`.

Les autres modèles du registre ne sont pas utilisables ici :

- **`BAAI/bge-reranker-v2-m3`** (multilingue, Apache-2.0, 2,2 Go) prend **7,7 s pour 20
  passages** sur cette machine, ce qui est inutilisable à chaque recherche.
- **`jinaai/jina-reranker-v2-base-multilingual`** est sous licence CC-BY-NC-4.0 (pas d'usage
  commercial), et libembedding-ng refuse de le charger par défaut.

Les lignes « sans reclassement » ont été rejouées avec les mêmes versions (mêmes scores qu'avant,
20 ms au p50). La ligne jina date de whoosh-ng 8.0.0 et libembedding-ng 2.1.0.

**Portée de ces mesures :** 50 questions par langue, donc une question vaut 0,02. Les écarts entre
les rerankers multilingues et la référence tiennent à deux ou trois questions : ils indiquent une
tendance, pas un classement. La mesure de libembedding-ng sur BEIR SciFact (anglais, 300 questions,
`benchmarks/reranking/results_beir_multilingual.md`) est plus solide : nDCG@10 de 0,713 sans
reranker, 0,738 avec gte-multilingual, 0,737 avec Horizon small, 0,732 avec jina turbo. Elle ne
couvre pas le français.

**Coût, remesuré avec whoosh-ng 8.0.4 et libembedding-ng 2.3.1** (2 vCPU à 2,1 GHz) : environ
0,3 s de plus par recherche dans ce banc (0,4 à 0,5 s à la mesure précédente, sur une machine
différente), mêmes scores. Sur une même machine, 20 passages courts avec gte passent de 0,36 s
(2.3.0) à 0,32 s (2.3.1) ; Horizon small ne change pas de façon visible (0,35 et 0,37 s).

**Conclusion :** gte-multilingual est le modèle conseillé (tendance favorable ici, gain mesuré sur
SciFact, pas de perte en français). Le réglage reste désactivé par défaut à cause de la latence. Il
s'applique aux outils de recherche et à la synthèse, et au rappel automatique seulement si
`rerank_in_recall` est coché.

## Troisième liste : vecteurs creux (`sparse_model`)

Mesuré le 2026-12-31 (2 vCPU Xeon 2,1 GHz, 330 documents, whoosh-ng 8.2, libembedding-ng 2.6,
modèle `dorel14/opensearch-neural-sparse-encoding-multilingual-v1-int8`, 503 Mo). Fusion RRF à
trois listes : BM25, dense (e5-small) et creux.

| Corpus | Mode | R@1 | R@5 | MRR | Paraphrases R@1 | p50 |
|---|---|---|---|---|---|---|
| FR | Hybride RRF (défaut) | 0,760 | 0,860 | 0,800 | 0,40 | 15,7 ms |
| FR | + creux | 0,800 | 0,880 | 0,832 | 0,50 | 19,3 ms |
| EN | Hybride RRF (défaut) | 0,760 | 0,840 | 0,789 | 0,45 | 17,3 ms |
| EN | + creux | 0,780 | 0,880 | 0,804 | 0,45 | 21,1 ms |

Gain de +0,032 (FR) et +0,015 (EN) de MRR pour environ 4 ms de latence en plus. Les
vecteurs creux se calculent en arrière-plan avec les vecteurs denses (une écriture par lot) ;
sur cette machine, 330 documents s'indexent en 48 à 60 s avec le modèle creux. La troisième
liste n'entre en jeu qu'une fois tous les documents équipés, et seulement en RRF. Option
désactivée par défaut : le modèle pèse 503 Mo.

## Pas encore mesuré

- Rappel unifié (`recall_mode: unified`) et collections : ce script ne mesure que l'index mémoire.
  Le seuil de pertinence ne s'applique qu'aux souvenirs, pas encore aux fiches de veille et aux
  collections injectées.
- Autres modèles d'embeddings (bge-m3, multilingual-e5-base) et machines ARM.
- Exactitude des réponses sur LongMemEval, LoCoMo ou sdebench : elle demande une boucle d'agent
  complète, avec un modèle de réponse et un juge. La récupération de LongMemEval est mesurée
  plus haut.
- Variance sur plusieurs graines et corpus réels : ce corpus est synthétique et court (un écart de
  0,02 vaut une requête).
