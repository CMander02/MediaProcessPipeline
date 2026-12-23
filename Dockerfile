FROM node:22-bookworm-slim AS frontend
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund --replace-registry-host=always --maxsockets=6
# Keep the article extractor available without shipping all frontend dependencies.
RUN npm install --prefix /parser --ignore-scripts --no-audit --no-fund \
    "defuddle@$(node -p 'require("./node_modules/defuddle/package.json").version')"
COPY web/tsconfig*.json web/vite.config.ts web/release.config.json web/index.html ./
COPY web/src/ src/
COPY web/public/ public/
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.9.21 AS uv
FROM python:3.11-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    MPP_CONFIG_FILE=/state/config.json HOME=/state \
    PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/backend \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates libgomp1 \
    && rm -rf /var/lib/apt/lists/* && mkdir /state && chown 1000:1000 /state
COPY pyproject.toml ./
RUN uv sync --no-dev --no-install-project --no-cache --no-python-downloads
COPY backend/app/ backend/app/
COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
COPY --from=frontend /parser/node_modules web/node_modules/
COPY --from=frontend /web/dist web/dist/
# A private checkout may have mode 0600 files and 0700 directories.
RUN chmod -R a+rX backend web/dist && chmod a+r pyproject.toml
USER 1000:1000
EXPOSE 18000
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:18000/health', timeout=4).close()"]
CMD ["python", "-m", "app.cli", "serve", "--host", "0.0.0.0", "--port", "18000"]
