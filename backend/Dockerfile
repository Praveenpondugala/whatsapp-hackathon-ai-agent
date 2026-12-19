FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    EMBEDDING_CACHE_DIR=/models
WORKDIR /app

# DejaVu: a Unicode font for PDF downloads (participant names in any script).
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock

# Bake the embedding model into the image so the container needs no download at runtime.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/models')"

COPY alembic.ini start.sh ./
COPY alembic ./alembic
COPY app ./app
RUN sed -i 's/\r$//' start.sh \
    && chmod +x start.sh \
    && useradd --system --uid 10001 --home-dir /app appuser \
    && chown -R appuser /app /models
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
# Applies pending migrations, then starts the API.
CMD ["./start.sh"]
