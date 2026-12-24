"""SA-44 branché sur le service documentaire : tableaux, DOCX, et OCR jamais indexé sans relecture."""
import io
import os

import pytest

from app.services.vector.chunking import ExtractionError, blocs_en_pages, extraire_pages

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def test_pdf_tableau_garde_une_seule_fois(tmp_path):
    platypus = pytest.importorskip("reportlab.platypus")
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet

    f, styles = tmp_path / "a.pdf", getSampleStyleSheet()
    platypus.SimpleDocTemplate(str(f)).build([
        platypus.Paragraph("Frais de la licence", styles["Heading1"]),
        platypus.Table([["Formation", "Frais"], ["Licence Big Data", "5200 DT"]],
                       style=platypus.TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)])),
        platypus.Paragraph("Paiement en trois tranches.", styles["Normal"]),
    ])
    [(page, texte)] = extraire_pages(f, "application/pdf")
    assert page == 1 and texte.count("5200 DT") == 1 and "Licence Big Data | 5200 DT" in texte
    assert "Paiement en trois tranches." in texte and "Frais de la licence" in texte


def test_docx(tmp_path):
    from docx import Document

    d = Document()
    d.add_heading("Programme", 1)
    d.add_table(rows=1, cols=2).cell(0, 0).text = "Maths"
    b = io.BytesIO()
    d.save(b)
    (tmp_path / "a.docx").write_bytes(b.getvalue())
    [(page, texte)] = extraire_pages(tmp_path / "a.docx", DOCX)
    assert page is None and texte.startswith("Programme") and "Maths" in texte
    (tmp_path / "b.docx").write_bytes(b"PK casse")
    with pytest.raises(ExtractionError, match="DOCX illisible"):
        extraire_pages(tmp_path / "b.docx", DOCX)


def test_ocr_jamais_indexe_sans_validation(tmp_path):
    from app.scripts.ocr_a_valider import AVERTISSEMENT

    ocr = {"kind": "text", "text": "Frais 52OO DT", "page": 1, "review_required": True}
    assert blocs_en_pages([ocr, {"kind": "text", "text": "natif", "page": 2, "bbox": [0, 0, 1, 1]}]) == [(2, "natif")]
    f = tmp_path / "a.md"
    f.write_text(f"{AVERTISSEMENT}\n\n## Page 1 (OCR)\n\nFrais 5200 DT", encoding="utf-8")
    with pytest.raises(ExtractionError, match="non validé"):
        extraire_pages(f, "text/markdown")
    f.write_text("## Page 1 (OCR)\n\nFrais 5200 DT", encoding="utf-8")  # relu, ligne supprimée
    assert "5200 DT" in extraire_pages(f, "text/markdown")[0][1]


def test_pdf_scanne_refuse_puis_ocr_a_relire(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    import shutil

    from app.scripts import ocr_a_valider

    source = pymupdf.open()
    source.new_page().insert_text((60, 120), "Frais de scolarite 5200 DT", fontsize=28)
    image = source[0].get_pixmap(dpi=150)
    scan = pymupdf.open()
    scan.new_page().insert_image(scan[0].rect, pixmap=image)
    f = tmp_path / "scan.pdf"
    scan.save(f)
    with pytest.raises(ExtractionError, match="ocr_a_valider"):
        extraire_pages(f, "application/pdf")
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract absent")
    assert ocr_a_valider.main([str(f)]) == 0
    produit = tmp_path / "scan.ocr-a-valider.md"
    assert "5200" in produit.read_text(encoding="utf-8")
    with pytest.raises(ExtractionError, match="non validé"):
        extraire_pages(produit, "text/markdown")


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL non défini")
def test_api_scan_refuse_puis_texte_relu_retrouve():
    """Point laissé ouvert par SA-44 : API documents -> extraction -> FAISS -> /rag/search."""
    pymupdf = pytest.importorskip("pymupdf")
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.main import app
    from app.services import indexing
    from app.services.rag.vector_retriever import FaissRetriever
    from app.services.vector import get_vector_index

    client, admin = TestClient(app), {"X-Admin-Token": get_settings().admin_api_token}

    def indexer():
        with SessionLocal() as db:
            indexing.traiter(db, get_vector_index(), max_jobs=200)

    def codes():
        return {p.document_id for p in FaissRetriever().search("zyglotron mondialisation", top_k=20).results}

    scan = pymupdf.open()
    scan.new_page()  # page sans texte = scan
    r = client.post("/api/v1/documents", headers=admin, files={"fichier": ("eco.pdf", scan.tobytes(), "application/pdf")},
                    data={"code": "TEST-SA44-SCAN", "titre": "Scan", "type_document": "brochure", "etablissement_code": "ISB"})
    assert r.status_code == 201, r.text
    doc = r.json()["id"]
    try:
        assert client.post(f"/api/v1/documents/{doc}/publier", headers=admin).status_code == 200
        indexer()
        etat = client.get(f"/api/v1/documents/{doc}/indexation", headers=admin).json()
        assert etat["etat"] == "echoue" and "ocr_a_valider" in etat["dernier_traitement"]["erreur"]
        assert "TEST-SA44-SCAN" not in codes()

        r = client.post(f"/api/v1/documents/{doc}/versions", headers=admin,
                        files={"fichier": ("eco.md", "Zyglotron : mondialisation et innovation.".encode(), "text/markdown")})
        assert r.status_code in (200, 201), r.text
        indexer()
        assert "TEST-SA44-SCAN" in codes()
    finally:
        client.post(f"/api/v1/documents/{doc}/retirer", headers=admin)  # un document publié ne se supprime pas
        assert client.delete(f"/api/v1/documents/{doc}", headers=admin).status_code == 204
        indexer()


def test_extraction_identique_a_la_copie_d_islem():
    """ai/extraction (branche SA44-SA45) est la référence ; backend/ en contient une copie car l'image Docker
    de l'API ne voit que backend/. Modifier l'une sans l'autre fait échouer ce test."""
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    reference = backend.parent / "ai" / "extraction"
    if not reference.is_dir():
        pytest.skip("ai/ absent (image Docker)")
    for nom in ("service.py", "pdf_extraction.py", "ocr.py"):
        assert (reference / nom).read_text(encoding="utf-8") == (backend / "app/services/documents/extraction" / nom).read_text(encoding="utf-8"), nom
