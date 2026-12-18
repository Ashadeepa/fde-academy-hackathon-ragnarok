# Packs your assistant and LaneSure's data into one container for Google Cloud Run or any container host.
FROM python:3.12-slim
# pdftotext (poppler) keeps table columns when reading PDFs. Scans, photos and audio come from app/media_cache.json.
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir -r app/requirements.txt
COPY . .
# Set TYPESAFE_API_KEY (and optionally GROQ_API_KEY, SIU_PDF_PASSWORD) as secrets or environment variables on your host, never in this file.
CMD ["python", "app/app.py"]
