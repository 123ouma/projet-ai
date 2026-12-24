"""Configuration centralisée, lue depuis les variables d'environnement (.env).

Aucun secret n'est écrit en dur : voir .env.example à la racine du projet.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> dossier backend/ (qui contient database/)
_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Application
    app_name: str = "SmartCampus AI API"
    environment: str = "development"
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:3000"]

    # Base de données (SA-16)
    database_url: str = "postgresql+psycopg://smartcampus:smartcampus@localhost:5432/smartcampus"
    database_echo: bool = False
    migrations_dir: Path = _ROOT / "database" / "migrations"
    seeds_dir: Path = _ROOT / "database" / "seeds"

    # Catalogue (SA-20 / SA-21)
    annee_universitaire_courante: str = "2026-2027"

    # Protection provisoire des routes d'écriture, en attendant SA-28 (auth et rôles)
    admin_api_token: str | None = None

    # Documents officiels (SA-41) : fichiers sur disque (volume persistant en Docker)
    documents_dir: Path = _ROOT / "storage" / "documents"
    documents_max_mb: int = 20

    # Base vectorielle FAISS (SA-46) : index sur disque, passages et embeddings dans PostgreSQL
    vector_index_dir: Path = _ROOT / "storage" / "faiss"
    # hashing (tests, sans modèle) | ollama (recommandé : bge-m3) | sentence_transformers
    embedding_provider: str = "hashing"
    embedding_model: str = "bge-m3"
    embedding_dim: int = 512  # utilisé seulement par « hashing »
    embedding_api_url: str = "http://127.0.0.1:11434"  # Ollama
    embedding_timeout_seconds: float = 60.0
    embedding_query_prefix: str = ""  # ex. « query: » pour les modèles e5
    embedding_passage_prefix: str = ""  # ex. « passage: » pour les modèles e5
    chunk_size: int = 800  # taille cible d'un passage (caractères)
    chunk_overlap: int = 120  # chevauchement entre deux passages consécutifs

    # Recherche pour le RAG (SA-53) : « faiss » (moteur réel) ou « simulated » (corpus de test)
    # « avance » : mêmes documents que « faiss », avec BM25 + RRF + Cross-Encoder
    # « corpus » : corpus hybride d'Islem (V4, V5) (SA-45), uniquement ses passages validés
    rag_retriever: str = "faiss"
    rag_mode: str = "hybride"  # dense | lexical | hybride
    rag_top_candidats: int = 10  # passages notés par le Cross-Encoder
    rag_top_final: int = 3  # passages transmis au LLM
    rag_rerank: bool = True  # demande requirements-rerank.txt ; sans lui, l'ordre de recherche est gardé
    rag_rerank_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    rag_filtre_auto: bool = True  # « ... à l'IIT ? » limite la recherche à l'IIT
    rag_corpus_index_dir: Path = _ROOT / "storage" / "faiss_corpus"
    # Adresse publique de l'API, pour construire le lien des sources (ex. https://api.smartcampus.tn).
    # Vide : lien relatif /api/v1/documents/{id}/fichier
    public_api_url: str = ""

    # Worker d'indexation (SA-49 / SA-50)
    indexer_poll_seconds: float = 5.0  # attente entre deux passages quand il n'y a rien à faire
    indexer_lot: int = 20  # traitements max par passage
    indexer_max_tentatives: int = 3  # essais automatiques en cas d'erreur passagère (SA-50)
    indexer_delai_relance_seconds: int = 30  # délai avant le 2e essai, doublé ensuite
    indexer_timeout_minutes: int = 30  # « en_cours » depuis plus longtemps = worker interrompu

    # Mémoire temporaire des conversations (SA-26)
    memory_backend: str = "postgres"  # "postgres" ou "memory"
    memory_ttl_minutes: int = 60  # expiration après inactivité
    memory_max_messages: int = 20  # messages max envoyés au LLM
    memory_max_chars: int = 8000  # taille max du contexte envoyé au LLM
    memory_max_stored: int = 100  # messages max conservés par session

    # Service LLM local d'Oumayma (RC3, Ollama) — SA-36
    llm_api_url: str = "http://127.0.0.1:8001"  # URL de base du service (llm_service_final)
    llm_api_key: str | None = None  # optionnelle : envoyée en X-API-Key si le service l'exige
    llm_timeout_seconds: float = 120.0  # génération CPU : ~6 s en moyenne, plus au premier appel


@lru_cache
def get_settings() -> Settings:
    return Settings()
