# Contexte de construction : la racine du dépôt (voir docker-compose.yml).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/backend

COPY backend/requirements.lock ./
RUN pip install -r requirements.lock

COPY backend/ ./
# Document de démonstration utilisé par seed_demo.
COPY tests/fixtures/demo /srv/tests/fixtures/demo

RUN useradd --system --no-create-home app
USER app

EXPOSE 8000
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--timeout", "120"]
