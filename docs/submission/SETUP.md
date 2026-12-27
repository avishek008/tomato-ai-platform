# Local setup without Docker

Use a development host with Python 3.12, Node 20.20.2, npm 10.8.2, PostgreSQL 16, pgvector and Redis. The recorded run used pgvector 0.8.5. Run commands from the repository root unless indicated.

## Prepare dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt -r backend/requirements-embeddings.txt
python -m pip check
(cd frontend && npm ci)
test -f .env || cp .env.example .env
pg_isready
redis-cli ping
```

## Database prerequisites

Use an isolated PostgreSQL installation. The configured setup uses the migration owner `tomato_owner`, limited runtime role `tomato_app`, database `tomato_ai` and a separate `tomato_ai_concurrency_test` database for destructive test fixtures. On a **fresh local cluster only**, an administrator can create the roles and databases with these interactive commands. Skip objects that already exist. Keep the migration and runtime passwords separate.

```bash
sudo -u postgres createuser --login --pwprompt tomato_owner
sudo -u postgres createuser --login --pwprompt tomato_app
sudo -u postgres createdb --owner=tomato_owner tomato_ai
sudo -u postgres createdb --owner=tomato_owner tomato_ai_concurrency_test
sudo -u postgres psql -v ON_ERROR_STOP=1 -d tomato_ai -c 'CREATE EXTENSION IF NOT EXISTS vector'
sudo -u postgres psql -v ON_ERROR_STOP=1 -d tomato_ai_concurrency_test -c 'CREATE EXTENSION IF NOT EXISTS vector'
```

The server must already have pgvector installed. Set the runtime values in the ignored local `.env` using the example and `backend/shared/config.py`. Set DB_HOST to 127.0.0.1, DB_PORT to 5432, DB_NAME to tomato_ai, DB_USER to tomato_app, DB_PASSWORD to the runtime password and REDIS_URL to your local Redis URL. Use PROVIDER_MODE=mock and EVAL_ENABLED=false for the demo. Keep secrets out of Git and frontend build variables.

```bash
python -m alembic upgrade head
python -m alembic current
python -m alembic heads
```

Enter the owner password when Alembic prompts. Verify that runtime table privileges are present. Review the repository’s database grants and concurrency fixtures before enabling the full suite. The separate test database needs the expected schema and test permissions. Creating an empty database alone does not establish them. The measured run used provisioned databases. Fresh-cluster provisioning has not been independently verified.

For the real embedding test, provision model files once with network access before enabling offline mode.

```bash
python -m scripts.check_embeddings --download
HF_HUB_OFFLINE=1 python -m scripts.check_embeddings
```

## Start services

Use a separate terminal for each process. Start Python terminals at the repository root with `source .venv/bin/activate`. All listeners should remain on loopback.

### 1. Gateway

```bash
PROVIDER_MODE=mock EVAL_ENABLED=false HF_HUB_OFFLINE=1 python -m uvicorn backend.gateway.main:app --host 127.0.0.1 --port 8000
```

Check readiness from another terminal with `curl -fsS http://127.0.0.1:8000/ready`.

### 2. Control plane

Create a private random 64-character lowercase hexadecimal token in a password manager. Paste it at the hidden Bash prompt and use the same token to sign into the console.

```bash
read -rsp 'Admin token (hidden) ' TOMATO_ADMIN_TOKEN
echo
export TOMATO_ADMIN_TOKEN
PROVIDER_MODE=mock EVAL_ENABLED=false python -m uvicorn backend.control_plane.main:app --host 127.0.0.1 --port 8001
unset TOMATO_ADMIN_TOKEN
```

### 3. Dashboard

```bash
cd frontend
npm run dev
```

Open [the console](http://127.0.0.1:5173/#admin). Vite proxies admin requests to port 8001 and trace requests to port 8000. Create a test team and issue a key under **Teams → Team & keys**. Save the raw key privately when it is displayed. Admin tokens and team keys have different scopes.

### 4. Refund demo

```bash
PROVIDER_MODE=mock python -m backend.refund_agent.web
```

Enter the team key at the hidden prompt. Open [the refund page](http://127.0.0.1:8002/) using this exact loopback address. No live payment system is connected.

### 5. Evaluation worker

Queue a job in the console first. Then run the worker with a key for that team.

```bash
PROVIDER_MODE=mock python -m scripts.run_evaluation_worker --once
```

One invocation claims at most one job. Refresh the job in the console after completion. For release verification, follow [the recorded methodology](RESULTS.md).
