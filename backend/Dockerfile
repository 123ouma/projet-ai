# Image commune API + worker (architecture §9). Construite depuis le dossier backend/.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# OCR à la demande (app/scripts/ocr_a_valider.py, SA-44)
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-fra && rm -rf /var/lib/apt/lists/*

COPY app ./app
COPY database /database
ENV MIGRATIONS_DIR=/database/migrations SEEDS_DIR=/database/seeds

RUN useradd --create-home appuser \
    && mkdir -p /data/documents /data/faiss && chown -R appuser /data
ENV DOCUMENTS_DIR=/data/documents VECTOR_INDEX_DIR=/data/faiss
USER appuser

EXPOSE 8000
CMD ["sh", "-c", "python -m app.db.migrate && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
