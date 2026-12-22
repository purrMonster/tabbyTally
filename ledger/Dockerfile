FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY ledger/package.json ledger/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY ledger/tsconfig.json ledger/vite.config.ts ./
COPY ledger/web ./web
RUN npm run build

FROM python:3.14-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir "psycopg[binary]==3.3.3" PyNaCl==1.6.2 fastapi==0.168.4 uvicorn==0.58.0 && useradd --create-home app
COPY processing /app/processing
COPY imap-receiver /app/imap-receiver
COPY ledger/pyproject.toml /app/ledger/pyproject.toml
COPY ledger/src /app/ledger/src
COPY --from=web /web/src/tabby_ledger/static /app/ledger/src/tabby_ledger/static
RUN pip install --no-cache-dir --no-deps /app/processing /app/ledger
# Set-up applies the reader's migrations too.
ENV PYTHONPATH=/app/imap-receiver
USER app
ENTRYPOINT ["tabby-ledger"]
