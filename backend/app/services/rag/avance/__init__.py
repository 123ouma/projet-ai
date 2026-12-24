"""SA-53 avancé : recherche hybride, reranking Cross-Encoder, parent-child, évaluation.

hybride.py    BM25 et fusion RRF                      (post-retrieval : aucun modèle)
reranker.py   Cross-Encoder
pipeline.py   Top-10 -> rerank -> Top-3 -> parent
corpus_v4.py  index FAISS du corpus V4 d'Islem (SA-45)
sources.py    documents publiés de PostgreSQL
metriques.py  Precision@K, Recall@K, Hit@K, MRR, NDCG@K, latences
"""
