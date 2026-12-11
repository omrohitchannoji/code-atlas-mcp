# Development log

## Step 0 — Setup

From the project root, create the environment and install the package with its development tools.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
```

Run the checks with the project's Python and tools.

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\ruff check .
.\.venv\Scripts\mypy src
```

On a fresh checkout, create a local `.env` file and set `POSTGRES_PASSWORD` to a password of your choice. Compose reads that file when it starts PostgreSQL. Enable pgvector once per database.

```powershell
docker compose up -d --wait
docker compose exec -T db psql -U codeintel -d codeintel -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

Python on Windows connects to `127.0.0.1` on port `15432`. Docker forwards that connection to PostgreSQL on port `5432` inside the container. If the Windows port is unavailable, set `CODEINTEL_DB_PORT` in `.env` to an available port and run the Compose startup command again.

To check the published port from Windows after startup, run the commands below. The first prints the local address and port, and the second should return `True` with the default configuration.

```powershell
docker compose port db 5432
Test-NetConnection 127.0.0.1 -Port 15432 -InformationLevel Quiet
```

### My notes

- What I built:
- How it works:
- One decision I made:
- An edge case:
- What I can explain in an interview:
