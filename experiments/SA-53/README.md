# SA-53 : recherche avancée

| Fichier | Rôle |
|---|---|
| `09_SA53_Evaluation_V5.ipynb` | évaluation sur le corpus V5, reconstruit depuis V4 et isb.tn ou fourni par Islem |
| `questions_v5.jsonl` | 79 questions : 45 en français, 10 sur les semestres, 12 en anglais, 12 en arabizi |
| `08_SA53_Advanced_Retrieval.ipynb`, `questions_v4.jsonl` | évaluation V4, figée sur le commit `4af6a79` |

## Adaptation au corpus V5
- Provenance `VERIFIED_HTML_XPATH` acceptée à côté des blocs SA-42. Refus si une preuve manque, vient d'une autre page ou d'un
  autre semestre, ou ne couvre pas le texte.
- Titres seuls résiduels ignorés : les 3 signalés par Islem, et un fragment « M » de `isb-minf`.
- Publication dans l'API refusée tant que le manifest indique `academic_content_verified` ou `privacy_review_completed` à `false`.
- Vérifié sur la sortie réelle de `run_pipeline.py`, lancé avec le corpus V4 et des programmes fictifs. La V5
  a ensuite été reconstruite dans Colab avec les vraies pages.

BM25 seul, sur V4, par langue : Hit@1 de 0,733 en français (45 questions), 0,667 en arabizi (12) et **0,250 en anglais** (12).
Les questions en arabizi gardent beaucoup de mots français, ce qui aide BM25. Toutes les questions sont à relire par l'équipe.

## Résultats sur le corpus V5 (Colab CPU, 25/12/2026)
| 79 questions, 10 candidats | Hit@1 | Hit@3 | MRR | NDCG@3 | Établissement | Formation |
|---|---:|---:|---:|---:|---:|---:|
| Dense | 0,468 | 0,633 | 0,568 | 0,497 | 0,937 | 0,772 |
| Dense + Cross-Encoder | 0,608 | 0,722 | 0,663 | 0,634 | 0,962 | 0,797 |
| BM25 | 0,608 | 0,785 | 0,710 | 0,671 | 0,924 | 0,797 |
| BM25 + Cross-Encoder | 0,759 | 0,861 | 0,809 | 0,765 | 0,975 | 0,911 |
| Hybride | 0,544 | 0,759 | 0,659 | 0,609 | 0,975 | 0,886 |
| Hybride + Cross-Encoder | 0,696 | 0,823 | 0,761 | 0,717 | 0,987 | 0,873 |

| Hit@3 par type de question (avec Cross-Encoder) | Français (45) | Semestres (10) | Anglais (12) | Arabizi (12) | Toutes (79) |
|---|---:|---:|---:|---:|---:|
| Dense, 10 candidats | 0,778 | 0,300 | 0,917 | 0,667 | 0,722 |
| BM25, 10 candidats | 0,933 | 0,900 | 0,583 | 0,833 | 0,861 |
| BM25, 10 + filtre semestre | 0,933 | 1,000 | 0,583 | 0,833 | 0,873 |
| Hybride, 10 candidats | 0,844 | 0,500 | 0,917 | 0,917 | 0,823 |
| **Hybride, 10 + filtre semestre** | 0,844 | 0,700 | 0,917 | 0,917 | 0,848 |
| Hybride, 20 candidats | 0,933 | 0,700 | 0,917 | 0,667 | 0,861 |
| Hybride, 20 + filtre semestre | 0,933 | 0,800 | 0,917 | 0,667 | 0,873 |

| 45 questions en français, avec Cross-Encoder | Hit@1 | Hit@3 | MRR |
|---|---:|---:|---:|
| V4 / V5, BM25 | 0,867 / 0,867 | 0,933 / 0,933 | 0,906 / 0,902 |
| V4 / V5, hybride | 0,800 / 0,778 | 0,844 / 0,844 | 0,832 / 0,812 |

**Ce qu'on retient**
- **Le Cross-Encoder améliore les trois stratégies** (+0,10 de MRR en moyenne), pour environ 1,1 s avec 10 candidats et 2,1 s avec 20, sur processeur.
- **La V5 apporte les programmes par semestre** : ces 10 questions n'avaient aucune réponse exploitable dans V4. Sur les 45 questions en français, V4 et V5 sont équivalentes.
- **BM25 est le meilleur en français et sur les semestres, mais échoue en anglais** (0,583 contre 0,917 pour l'hybride).
- **Le filtre par semestre aide** : +2 questions sur 10 pour l'hybride, +1 pour BM25.
- **Choix proposé : hybride + Cross-Encoder + filtre par semestre, 10 candidats.** C'est la seule configuration à 0,70 ou plus dans chaque groupe. Passer à 20 candidats double le temps pour 2 questions de plus sur 79, et en perd 3 en arabizi.

**Limites**
- Groupes de 10 à 12 questions : une question y vaut 8 à 10 points. Les écarts entre les meilleures configurations ne sont pas significatifs.
- Le filtre par semestre a été ajouté après avoir vu les échecs sur ces mêmes questions : à confirmer sur de nouvelles questions.
- Questions écrites à partir du corpus, à relire par l'équipe ; l'arabizi garde beaucoup de mots français.
- V5 reconstruite le 25/12/2026 depuis V4 et isb.tn : 172 parents et 381 childs, contre 177 et 390 annoncés par Islem. À comparer avec son archive.
- Corpus non validé : l'API refuse cet index.

# Évaluation sur le corpus V4

`08_SA53_Advanced_Retrieval.ipynb` compare dense, BM25 et hybride, avec et sans Cross-Encoder, pour K = 1, 3, 5, 10.
Il contient aussi les résultats mesurés et la conclusion. Dans Colab : *Tout exécuter*, puis choisir les deux zips V4 d'Islem. Ils ne sont **pas** dans ce dépôt public : leur manifest
indique que la relecture du contenu et de la confidentialité n'est pas faite.

`questions_v4.jsonl` : 45 questions notées par parent (2 = réponse, 1 = utile), écrites en lisant le corpus, à relire par l'équipe.
Le notebook récupère le code du backend depuis la branche GitHub : elle doit donc être publiée avant de le lancer.

## Résultats (Colab CPU, 24/12/2026)
397 childs indexés (titres seuls écartés), 45 questions, évaluation par parent. Cosinus texte / vecteur : 1,0.

| Stratégie (10 candidats) | Hit@1 | Hit@3 | Recall@3 | MRR | NDCG@3 | Établissement | Formation |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dense (MiniLM) | 0,644 | 0,733 | 0,643 | 0,702 | 0,599 | 0,933 | 0,822 |
| Dense + Cross-Encoder | 0,733 | 0,778 | 0,696 | 0,760 | 0,711 | 1,000 | 0,889 |
| BM25 | 0,733 | 0,889 | 0,804 | 0,823 | 0,778 | 0,956 | 0,889 |
| **BM25 + Cross-Encoder** | **0,867** | **0,933** | **0,835** | **0,906** | **0,856** | 1,000 | 0,978 |
| Hybride RRF | 0,733 | 0,800 | 0,704 | 0,783 | 0,687 | 0,956 | 0,911 |
| Hybride + Cross-Encoder | 0,800 | 0,844 | 0,741 | 0,832 | 0,753 | 1,000 | 0,956 |

| Candidats donnés au Cross-Encoder | 3 | 5 | 10 | 20 | 30 |
|---|---:|---:|---:|---:|---:|
| Hybride, Hit@1 / Hit@3 | 0,778 / 0,800 | 0,778 / 0,844 | 0,800 / 0,844 | 0,867 / 0,911 | 0,867 / 0,933 |
| BM25, Hit@1 / Hit@3 | – | 0,889 / 0,956 | 0,867 / 0,933 | 0,867 / 0,933 | 0,889 / 0,933 |
| Reranking, médiane (hybride) | 0,35 s | 0,57 s | 1,10 s | 2,20 s | 3,34 s |

La recherche seule prend environ 40 ms. Écarter les titres seuls change très peu les scores.

**À lire avec prudence.** Une question vaut 2,2 points : BM25 et hybride, avec Cross-Encoder, ne sont séparés que par 3 ou 4
questions. Les questions sont en français et reprennent souvent les mots du corpus, ce qui aide BM25. Sur les 20 questions qui
en reprennent le moins, BM25 reste devant de peu (Hit@3 : 17 contre 15). Ce tableau ne couvre
ni l'anglais ni l'arabizi, mesurés dans le notebook 09.

## À corriger dans le corpus V4
- Environ un child sur quatre n'est qu'un titre (« Programmes », « Semestre 1 ») ; l'index les écarte.
- Matières de tous les semestres rangées sous le dernier : « Semestre 6 » pour 10 pages de licences ISB, « Semestre 4 » pour
  2 mastères ISB ; les autres semestres sont vides. La page comptabilité n'a aucune matière.
- `isb-ief` décrit le transport, `isb-droit` la banque et la finance, `isb-transport` le Business Economics : à vérifier sur isb.tn.
- Tous les passages sont `TO_VERIFY` et `rag_eligible: false` : l'API refuse donc cet index tant que rien n'est validé.
