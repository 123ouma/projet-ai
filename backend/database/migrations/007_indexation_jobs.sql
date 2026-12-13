-- SA-49 : traitements d'indexation (synchronisation PostgreSQL -> base vectorielle FAISS).
--
-- Le worker (python -m app.workers.indexer) transforme les changements non traités
-- (document_changes.traite_le IS NULL) en traitements, un par document, puis les exécute :
--   « indexer » : extraire le texte, découper en passages, calculer les embeddings, remplacer
--                 les passages du document dans document_chunks et dans FAISS ;
--   « retirer » : supprimer les passages et vecteurs d'un document retiré, interne ou supprimé.
--
-- Suivi de l'état : en_attente -> en_cours -> termine | echoue.

CREATE TABLE indexation_jobs (
    id                BIGSERIAL    PRIMARY KEY,
    document_id       INTEGER      NOT NULL,
    document_code     VARCHAR(60)  NOT NULL,
    action            VARCHAR(10)  NOT NULL CHECK (action IN ('indexer', 'retirer')),
    version           INTEGER,                        -- version indexée (action « indexer »)
    statut            VARCHAR(10)  NOT NULL DEFAULT 'en_attente'
        CHECK (statut IN ('en_attente', 'en_cours', 'termine', 'echoue')),
    force             BOOLEAN      NOT NULL DEFAULT FALSE,  -- réindexer même si déjà à jour
    tentatives        INTEGER      NOT NULL DEFAULT 0,
    passages          INTEGER,                        -- passages indexés (ou supprimés)
    erreur            TEXT,
    prochain_essai_le TIMESTAMPTZ  NOT NULL DEFAULT now(),
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    demarre_le        TIMESTAMPTZ,
    termine_le        TIMESTAMPTZ
);
-- Au plus UN traitement en attente par document : les changements rapprochés sont regroupés.
CREATE UNIQUE INDEX uq_jobs_un_en_attente ON indexation_jobs (document_id) WHERE statut = 'en_attente';
CREATE INDEX idx_jobs_a_faire ON indexation_jobs (prochain_essai_le, id) WHERE statut = 'en_attente';
CREATE INDEX idx_jobs_document ON indexation_jobs (document_id, id);
CREATE TRIGGER trg_jobs_updated BEFORE UPDATE ON indexation_jobs
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Lien changement -> traitement qui l'a pris en compte
ALTER TABLE document_changes
    ADD COLUMN job_id BIGINT REFERENCES indexation_jobs(id) ON DELETE SET NULL;
