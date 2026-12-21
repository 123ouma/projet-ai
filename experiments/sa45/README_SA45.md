# SA-45 — Hybrid V4 Chunking & Embeddings

## Objectif

Optimiser le corpus documentaire SmartCampus selon
les remarques du professeur et le cours RAG.

## Améliorations

- Reclassification des 30 sections UNCLASSIFIED.
- Séparation préliminaire des contenus SQL et RAG.
- Découpage adaptatif préservant les phrases et les lignes.
- Comparaison des tailles 64, 100 et 120 tokens.
- Comparaison des overlaps 0 et 15 tokens.
- Architecture hiérarchique Parent-Child.
- Préservation de 26 unités de tableau.
- Contrôles d'intégrité et de provenance.

## Configuration expérimentale V4

- Child size : 100 tokens.
- Parent size : 600 tokens.
- Overlap adaptatif cible : 15 tokens.
- Embedding : paraphrase-multilingual-MiniLM-L12-v2.
- Dimensions : 384.
- Normalisation : L2.

## Résultats

| Version | Children | Parents | Formations |
|---|---:|---:|---:|
| Recursive V2 | 2072 | 0 | 39 |
| Hybrid V3 | 840 | 281 | 39 |
| Hybrid V4 | 519 | 263 | 38 |

Réduction du nombre de fragments :
- 74,95 % par rapport à Recursive V2.
- 38,21 % par rapport à Hybrid V3.

## Embeddings V4

- 519 vecteurs de dimension 384 générés.
- Temps d'encodage CPU : 102,78 secondes.
- Taille de la matrice : 0,76 Mio.

## Validation

Les contrôles structurels et de provenance sont passés.

## Limites

- Le corpus reste expérimental.
- La formation isb-economie nécessite une source complémentaire.
- Les informations structurées en revue ne sont pas encore validées dans PostgreSQL.
- La taille des fragments est provisoire.
- La pertinence du retrieval V4 reste à évaluer.
- La réduction du nombre de chunks ne garantit pas une amélioration de la pertinence.

## Intégration

Les données expérimentales sont transmises séparément.

Marwen reconstruira l'index FAISS à partir des embeddings V4,
en respectant le mapping entre vecteurs et chunks.

