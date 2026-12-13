-- SA-46 : passages des documents, liés à la base vectorielle FAISS.
--
-- Chaque ligne est un passage d'une version de document. Son id (BIGSERIAL) est aussi
-- l'identifiant du vecteur dans l'index FAISS : la recherche FAISS renvoie des id, et
-- PostgreSQL fournit le texte et les métadonnées (titre, établissement, pages...).
-- L'embedding est aussi gardé ici : l'index FAISS peut être reconstruit sans recalcul.
--
-- Pas de clé étrangère vers documents : quand un document est supprimé, ses passages
-- restent le temps que le worker (SA-49 / SA-50) retire aussi leurs vecteurs de FAISS.
-- La recherche joint toujours documents : un passage orphelin n'est jamais renvoyé.

CREATE TABLE document_chunks (
    id              BIGSERIAL    PRIMARY KEY,
    document_id     INTEGER      NOT NULL,
    version         INTEGER      NOT NULL,
    chunk_index     INTEGER      NOT NULL CHECK (chunk_index >= 1),
    chunk_code      TEXT         NOT NULL UNIQUE,      -- ex. IIT-TARIFS-2026-v2-CH-0003
    contenu         TEXT         NOT NULL CHECK (length(contenu) > 0),
    content_hash    CHAR(64)     NOT NULL,             -- contenu normalisé, pour le dédoublonnage
    page_start      INTEGER,
    page_end        INTEGER,
    embedding       BYTEA        NOT NULL,             -- float32, normalisé
    embedding_model TEXT         NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (document_id, version, chunk_index)
);
CREATE INDEX idx_chunks_document ON document_chunks (document_id);
