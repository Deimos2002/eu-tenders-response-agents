FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml ./
COPY tw ./tw
# Editable, so tw.config finds data/ and web/dist next to the package.
RUN pip install -e .
COPY data ./data
COPY --from=web /web/dist ./web/dist
RUN useradd --system --uid 10001 app && mkdir -p data/outbox .cache && chown app data/outbox .cache
USER app
EXPOSE 8000
CMD ["uvicorn", "tw.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
