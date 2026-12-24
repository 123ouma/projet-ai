# SA-44 — Adaptive Document Extraction

## Features

- PDF extraction with PyMuPDF
- DOCX extraction with python-docx
- HTML extraction with BeautifulSoup
- Table preservation when supported
- Optional Tesseract OCR for pages without text
- OCR error handling and human-review metadata

## Backend integration

Module: app.services.documents.extraction.service

Interface:
extract(data, fmt, enable_ocr=False)

Returns:
- Extracted blocks
- Extraction warnings

OCR is optional and disabled by default.
Tesseract with French and English language packs is
required when OCR is enabled.

OCR results require human review before RAG publication.

## Validation

- 12 local unit tests passed (SA-42 and SA-44)
- 9 extraction tests passed in the collaborative backend
- Real OCR experiment performed on Google Colab
- 4 PDF pages processed
- 3619 characters recovered
- 30.30 seconds total OCR time

Full integration with the document API and retrieval
pipeline remains to be validated with the team.
