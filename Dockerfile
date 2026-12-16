# Single-container build: the dashboard and the API in one image. Meant for free demo hosts (Hugging Face
# Spaces, Render, Fly.io, Cloud Run ...). docker-compose keeps using backend/ and frontend/ with nginx.
#
#   docker build -t hackathon-agent .
#   docker run -p 7860:7860 --env-file deploy/demo.env.example hackathon-agent

FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
# The host injects PORT (Hugging Face Spaces uses 7860). The backend serves the built dashboard from STATIC_DIR.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    EMBEDDING_CACHE_DIR=/models STATIC_DIR=/app/static PORT=7860
WORKDIR /app

COPY backend/requirements.txt backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock

# Bake the embedding model into the image so the container needs no download at runtime.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/models')"

COPY backend/alembic.ini backend/start.sh ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY backend/scripts ./scripts
COPY --from=web /web/dist ./static
# uid 1000: what Hugging Face Spaces runs containers as
RUN sed -i 's/\r$//' start.sh \
    && chmod +x start.sh \
    && useradd --system --uid 1000 --home-dir /app appuser \
    && chown -R appuser /app /models
USER appuser

EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os, urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '7860'), timeout=4).status == 200 else 1)"
CMD ["./start.sh"]
