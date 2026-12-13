-- SA-48 : détection des changements des documents.
--
-- Un trigger enregistre automatiquement chaque ajout, modification ou suppression d'un document
-- dans document_changes : l'historique est complet, que le changement vienne de l'API (SA-41)
-- ou d'une requête SQL manuelle. Le worker d'indexation (SA-49) lit les lignes non traitées
-- (traite_le IS NULL) pour synchroniser la base vectorielle FAISS.
--
-- indexation_requise = le changement modifie ce que la recherche doit voir :
--   * le document entre ou sort de l'état « publié + public » (publication, retrait, visibilité) ;
--   * une nouvelle version d'un document publié et public ;
--   * la suppression d'un document.
-- Un simple changement de titre ou de description n'impose pas de réindexer : ces informations
-- sont lues dans documents au moment de la recherche.

CREATE TABLE document_changes (
    id                 BIGSERIAL    PRIMARY KEY,
    document_id        INTEGER      NOT NULL,          -- pas de clé étrangère : garde la trace des suppressions
    document_code      VARCHAR(60)  NOT NULL,
    operation          VARCHAR(6)   NOT NULL CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
    type_changement    VARCHAR(20)  NOT NULL CHECK (type_changement IN
        ('ajout', 'modification', 'nouvelle_version', 'publication', 'retrait', 'suppression')),
    ancien_statut      VARCHAR(10),
    nouveau_statut     VARCHAR(10),
    ancienne_version   INTEGER,
    nouvelle_version   INTEGER,
    champs_modifies    TEXT[]       NOT NULL DEFAULT '{}',
    indexation_requise BOOLEAN      NOT NULL,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT clock_timestamp(),
    traite_le          TIMESTAMPTZ                      -- rempli par le worker (SA-49)
);
CREATE INDEX idx_changes_document ON document_changes (document_id, id);
CREATE INDEX idx_changes_a_traiter ON document_changes (id) WHERE traite_le IS NULL;

CREATE OR REPLACE FUNCTION journaliser_changement_document() RETURNS trigger AS $$
DECLARE
    champs   TEXT[] := '{}';
    type_chg TEXT;
    avant    BOOLEAN;  -- indexable avant le changement (publié + public)
    apres    BOOLEAN;
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO document_changes (document_id, document_code, operation, type_changement,
                                      nouveau_statut, nouvelle_version, indexation_requise)
        VALUES (NEW.id, NEW.code, 'INSERT', 'ajout', NEW.statut, NEW.version_courante,
                NEW.statut = 'publie' AND NEW.visibilite = 'public');
        RETURN NEW;
    END IF;

    IF TG_OP = 'DELETE' THEN
        INSERT INTO document_changes (document_id, document_code, operation, type_changement,
                                      ancien_statut, ancienne_version, indexation_requise)
        VALUES (OLD.id, OLD.code, 'DELETE', 'suppression', OLD.statut, OLD.version_courante, TRUE);
        RETURN OLD;
    END IF;

    -- UPDATE : liste des colonnes réellement modifiées (updated_at et dates ignorées)
    IF NEW.code IS DISTINCT FROM OLD.code THEN champs := array_append(champs, 'code'); END IF;
    IF NEW.titre IS DISTINCT FROM OLD.titre THEN champs := array_append(champs, 'titre'); END IF;
    IF NEW.type_document IS DISTINCT FROM OLD.type_document THEN champs := array_append(champs, 'type_document'); END IF;
    IF NEW.etablissement_id IS DISTINCT FROM OLD.etablissement_id THEN champs := array_append(champs, 'etablissement_id'); END IF;
    IF NEW.formation_id IS DISTINCT FROM OLD.formation_id THEN champs := array_append(champs, 'formation_id'); END IF;
    IF NEW.langue IS DISTINCT FROM OLD.langue THEN champs := array_append(champs, 'langue'); END IF;
    IF NEW.visibilite IS DISTINCT FROM OLD.visibilite THEN champs := array_append(champs, 'visibilite'); END IF;
    IF NEW.statut IS DISTINCT FROM OLD.statut THEN champs := array_append(champs, 'statut'); END IF;
    IF NEW.version_courante IS DISTINCT FROM OLD.version_courante THEN champs := array_append(champs, 'version_courante'); END IF;
    IF NEW.source_url IS DISTINCT FROM OLD.source_url THEN champs := array_append(champs, 'source_url'); END IF;
    IF NEW.description IS DISTINCT FROM OLD.description THEN champs := array_append(champs, 'description'); END IF;

    IF cardinality(champs) = 0 THEN
        RETURN NEW;  -- rien d'utile n'a changé
    END IF;

    avant := OLD.statut = 'publie' AND OLD.visibilite = 'public';
    apres := NEW.statut = 'publie' AND NEW.visibilite = 'public';

    type_chg := CASE
        WHEN NEW.statut IS DISTINCT FROM OLD.statut AND NEW.statut = 'publie' THEN 'publication'
        WHEN NEW.statut IS DISTINCT FROM OLD.statut AND OLD.statut = 'publie' THEN 'retrait'
        WHEN NEW.version_courante IS DISTINCT FROM OLD.version_courante THEN 'nouvelle_version'
        ELSE 'modification'
    END;

    INSERT INTO document_changes (document_id, document_code, operation, type_changement,
                                  ancien_statut, nouveau_statut, ancienne_version, nouvelle_version,
                                  champs_modifies, indexation_requise)
    VALUES (NEW.id, NEW.code, 'UPDATE', type_chg, OLD.statut, NEW.statut,
            OLD.version_courante, NEW.version_courante, champs,
            avant IS DISTINCT FROM apres
            OR (apres AND (NEW.version_courante IS DISTINCT FROM OLD.version_courante
                           OR NEW.code IS DISTINCT FROM OLD.code)));
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_documents_changes
    AFTER INSERT OR UPDATE OR DELETE ON documents
    FOR EACH ROW EXECUTE FUNCTION journaliser_changement_document();
