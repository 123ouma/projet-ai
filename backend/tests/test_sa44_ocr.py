import unittest
from unittest.mock import patch

import pymupdf

from app.services.documents.extraction.service import extract


class TestAdaptiveOCR(unittest.TestCase):

    def create_pdf(self, text=None):
        with pymupdf.open() as doc:
            page = doc.new_page()

            if text:
                page.insert_text((50, 50), text)

            return doc.tobytes()

    @patch("app.services.documents.extraction.ocr.extract_page_ocr")
    def test_text_pdf_skips_ocr(self, mock_ocr):

        data = self.create_pdf("SmartCampus Programme")

        blocks, warnings = extract(
            data, "pdf", enable_ocr=True
        )

        mock_ocr.assert_not_called()
        self.assertTrue(blocks)

    @patch("app.services.documents.extraction.ocr.extract_page_ocr")
    def test_ocr_fallback(self, mock_ocr):

        mock_ocr.return_value = "Business Economics"

        blocks, warnings = extract(
            self.create_pdf(), "pdf", enable_ocr=True
        )

        mock_ocr.assert_called_once()
        self.assertEqual(blocks[0]["text"], "Business Economics")
        self.assertTrue(blocks[0]["review_required"])
        self.assertEqual(
            blocks[0]["extraction_method"], "OCR_TESSERACT"
        )

    @patch("app.services.documents.extraction.ocr.extract_page_ocr")
    def test_ocr_disabled(self, mock_ocr):

        blocks, warnings = extract(
            self.create_pdf(), "pdf"
        )

        mock_ocr.assert_not_called()
        self.assertEqual(blocks, [])

    @patch("app.services.documents.extraction.ocr.extract_page_ocr")
    def test_ocr_unavailable(self, mock_ocr):

        mock_ocr.side_effect = RuntimeError("OCR_UNAVAILABLE")

        blocks, warnings = extract(
            self.create_pdf(), "pdf", enable_ocr=True
        )

        self.assertEqual(blocks, [])
        self.assertTrue(
            any(w["code"] == "OCR_FAILED_REVIEW" for w in warnings)
        )
