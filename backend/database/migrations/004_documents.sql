-- SA-41 : documents officiels (brochures, règlements, fiches tarifs, conditions d'admission...).
-- Le fichier lui-même est stocké sur disque (architecture SA-4 §5 : répertoire dédié / volume
-- persistant) ; PostgreSQL garde les métadonnées et l'historique des versions.
--
-- Cycle de vie : brouillon -> publie -> retire (un document retiré peut être republié).
-- Seuls les documents « publie » ET « public » alimentent la recherche du chatbot (SA-46 / SA-53).

CREATE TABLE documents (
    id               SERIAL       PRIMARY KEY,
    code             VARCHAR(60)  NOT NULL UNIQUE CHECK (code ~ '^[A-Z0-9][A-Z0-9_-]*$'),
    titre            TEXT         NOT NULL CHECK (length(titre) > 0),
    type_document    VARCHAR(20)  NOT NULL DEFAULT 'autre'
        CHECK (type_document IN ('brochure', 'reglement', 'tarifs', 'admission', 'calendrier', 'programme', 'autre')),
    etablissement_id SMALLINT     REFERENCES etablissements(id) ON DELETE RESTRICT,
    formation_id     INTEGER      REFERENCES formations(id) ON DELETE SET NULL,
    langue           VARCHAR(5)   NOT NULL DEFAULT 'fr' CHECK (langue IN ('fr', 'en', 'ar')),
    visibilite       VARCHAR(10)  NOT NULL DEFAULT 'public' CHECK (visibilite IN ('public', 'interne')),
    statut           VARCHAR(10)  NOT NULL DEFAULT 'brouillon' CHECK (statut IN ('brouillon', 'publie', 'retire')),
    version_courante INTEGER      NOT NULL DEFAULT 1 CHECK (version_courante >= 1),
    source_url       TEXT,
    description      TEXT,
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    publie_le        TIMESTAMPTZ,
    retire_le        TIMESTAMPTZ
);
CREATE INDEX idx_documents_statut ON documents (statut);
CREATE INDEX idx_documents_etablissement ON documents (etablissement_id);
CREATE TRIGGER trg_documents_updated BEFORE UPDATE ON documents
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Une ligne par fichier déposé. La version courante est documents.version_courante.
CREATE TABLE document_versions (
    id            SERIAL       PRIMARY KEY,
    document_id   INTEGER      NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version       INTEGER      NOT NULL CHECK (version >= 1),
    nom_fichier   TEXT         NOT NULL,
    type_mime     VARCHAR(100) NOT NULL,
    taille_octets BIGINT       NOT NULL CHECK (taille_octets > 0),
    sha256        CHAR(64)     NOT NULL,
    chemin        TEXT         NOT NULL,          -- relatif au dossier DOCUMENTS_DIR
    note          TEXT,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (document_id, version)
);
