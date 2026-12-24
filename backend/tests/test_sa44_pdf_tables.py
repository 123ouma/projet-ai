import pymupdf

from app.services.documents.extraction.service import extract


def create_pdf_with_table():
    with pymupdf.open() as doc:
        page = doc.new_page()

        page.insert_text((50, 50), "Programme universitaire")

        for x in [50, 250, 400]:
            page.draw_line((x, 100), (x, 190))

        for y in [100, 130, 160, 190]:
            page.draw_line((50, y), (400, y))

        page.insert_text((60, 120), "Module")
        page.insert_text((260, 120), "Hours")

        page.insert_text((60, 150), "Mathematics")
        page.insert_text((260, 150), "60")

        page.insert_text((60, 180), "Programming")
        page.insert_text((260, 180), "45")

        page.insert_text((50, 230), "Admission requirements")

        return doc.tobytes()


def test_pdf_table_without_duplicate_text():
    blocks, warnings = extract(
        create_pdf_with_table(), "pdf"
    )

    tables = [
        b for b in blocks if b["kind"] == "table"
    ]

    native_text = "\n".join(
        b["text"]
        for b in blocks if b["kind"] == "text"
    )

    assert len(tables) == 1

    assert ["Mathematics", "60"] in [[c for c in row if c] for row in tables[0]["rows"]]
    assert ["Programming", "45"] in [[c for c in row if c] for row in tables[0]["rows"]]

    assert "Mathematics" not in native_text
    assert "Programming" not in native_text
    assert "Module" not in native_text
    assert "Hours" not in native_text
    assert "45" not in native_text


def test_pdf_preserves_surrounding_text():
    blocks, warnings = extract(
        create_pdf_with_table(), "pdf"
    )

    native_text = "\n".join(
        b["text"]
        for b in blocks if b["kind"] == "text"
    )

    assert "Programme universitaire" in native_text
    assert "Admission requirements" in native_text
