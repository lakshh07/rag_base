# Deploying RAGBase

The simplest production setup: **one Linux VM running the Docker Compose stack**, with
a reverse proxy in front for HTTPS. Everything below takes about 15 minutes.

## What runs where

| Container | Role |
|---|---|
| `api` | FastAPI on port 8000 (bound to 127.0.0.1; the proxy talks to it) |
| `worker` | Celery: parses, chunks and embeds uploaded documents |
| `migrate` | Runs `alembic upgrade head`, then exits. `api` and `worker` wait for it |
| `postgres`, `redis`, `qdrant`, `seaweedfs` | Data stores, private to the VM |

All published ports are bound to `127.0.0.1`. Docker-published ports skip host
firewalls like `ufw`, so this is what keeps the databases off the internet.

## 1. Server

- A VM with **4 GB RAM** or more (the local reranker and BM25 models need ~1 GB), Ubuntu 24.04.
- Install Docker: `curl -fsSL https://get.docker.com | sh`
- Point a domain (e.g. `api.example.com`) at the VM's IP.

## 2. Configure

```bash
git clone https://github.com/lakshh07/rag_base.git && cd rag_base
cp .env.example .env
```

Edit `.env`. For production, change at least:

```bash
ENVIRONMENT=production
DEBUG=false
POSTGRES_PASSWORD=<long random string>     # openssl rand -hex 24
S3_ACCESS_KEY=<random>
S3_SECRET_KEY=<long random string>
ADMIN_API_KEY=<long random string>         # openssl rand -hex 32
OPENAI_API_KEY=sk-...
```

`DATABASE_URL`, `REDIS_URL`, `QDRANT_URL` and `S3_ENDPOINT_URL` in `.env` are for
running on your laptop. Inside Docker, compose overrides them to use the container names.

## 3. Start

```bash
docker compose --profile app up -d --build
docker compose ps                              # api should become "healthy"
curl -s localhost:8000/health
```

## 4. HTTPS with Caddy

Caddy gets and renews TLS certificates automatically.

```bash
sudo apt install -y caddy
sudo tee /etc/caddy/Caddyfile >/dev/null <<'CADDY'
api.example.com {
    reverse_proxy localhost:8000 {
        flush_interval -1   # send SSE (streaming answers) immediately, no buffering
    }
}
CADDY
sudo systemctl reload caddy
```

Open only ports 22, 80 and 443 in the firewall.

## 5. First tenant

```bash
curl -s https://api.example.com/v1/tenants \
  -H "X-Admin-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{"name": "Acme", "plan": "free"}'
```

The response contains the tenant's API key. It is shown once and only its hash is stored.

## Day-2 operations

| Task | Command |
|---|---|
| Deploy a new version | `git pull && docker compose --profile app up -d --build` (migrations run first) |
| Logs | `docker compose logs -f api worker` |
| More ingestion throughput | `docker compose --profile app up -d --scale worker=3` |
| Back up Postgres | `docker compose exec -T postgres pg_dump -U rag_base rag_base \| gzip > backup.sql.gz` |
| Back up vectors | Qdrant snapshots: `curl -X POST localhost:6333/collections/chunks/snapshots` |

## Swapping in managed services

Every data store is reached through one env var, so moving to managed services is a
config change. Remove the matching service from the stack and set:

| Instead of | Use, e.g. | Set |
|---|---|---|
| `postgres` | Neon, RDS, Supabase | `DATABASE_URL` (keep the `postgresql+asyncpg://` prefix) |
| `redis` | Upstash, ElastiCache | `REDIS_URL` |
| `qdrant` | Qdrant Cloud | `QDRANT_URL`, `QDRANT_API_KEY` |
| `seaweedfs` | AWS S3, Cloudflare R2 | `S3_ENDPOINT_URL` (empty for AWS), `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET`, `S3_REGION` |

With all four managed, only `api` and `worker` remain. They then fit on any container
platform (Fly.io, Render, Railway, ECS) using this repo's `Dockerfile`:
`uvicorn ...` for the API, and `celery -A app.workers.celery_app worker` for the worker.
Run `alembic upgrade head` as a release step.
