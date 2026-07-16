# RDTools

Small-team R&D workflow platform. Production baseline uses React/Nginx, FastAPI, and PostgreSQL.

## Production Deployment

Requirements: Docker Engine with Compose plugin.

```bash
cp .env.example .env
# Replace every placeholder. Use different values for each secret:
openssl rand -hex 32

docker compose up -d --build
docker compose ps
curl --fail http://127.0.0.1:8080/healthz

# First deployment only: create system administrator interactively
docker compose exec backend python -m app.cli create-admin \
  --username admin --email admin@example.com
```

Public registration is disabled in production. Frontend: `http://127.0.0.1:8080`. Nginx proxies `/api/` to backend. Backend startup applies Alembic migrations before serving traffic.

For internet deployment, terminate TLS at a trusted reverse proxy, set `RDTOOLS_PUBLIC_ORIGIN=https://rdtools.example.com`, restrict `FORWARDED_ALLOW_IPS` to proxy network, and back up `postgres-data` plus `uploads` volumes.

## Operations

```bash
# Logs
docker compose logs -f --tail=200 backend frontend postgres

# Database backup
docker compose exec -T postgres pg_dump -U rdtools -d rdtools > rdtools.sql

# Database restore (maintenance window)
docker compose exec -T postgres psql -U rdtools -d rdtools < rdtools.sql

# Upgrade
docker compose build --pull
docker compose up -d
```

Never commit `.env`, database dumps, uploaded files, OAuth secrets, or AI API keys.
