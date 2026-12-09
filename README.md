# vector

Self-hosted training planner: creates, plans and suggests workouts for a day, a week or a period, based on the user's goal, profile and the equipment available.

Code name: `vector`

## Principles

- **Hybrid design** – deterministic code builds and validates every plan; an optional model only suggests a goal from text, writes block week titles and explains exercises.
- **Nothing invented** – every exercise comes from the curated exercise database.
- **Always valid** – every plan passes the validator before it is shown; a template-based fallback exists for every LLM step.
- **Rules plan every week** – `RulePlanner` builds the weeks from a goal profile (rules `goals.yaml`); a model may only suggest the goal and form values from the person's text, each with a quote.

## Development

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/), [uv](https://docs.astral.sh/uv/) (uv installs Python 3.12 itself), and for frontend work Node 24 with pnpm (`corepack pnpm …` works without installing pnpm globally).

Start the stack (PostgreSQL + backend + web; migrations run on startup):

```powershell
copy .env.example .env
docker compose up -d
```

Open <http://127.0.0.1:8080/> (`WEB_PORT`). The `web` service (Caddy) serves the frontend and proxies `/api/*` to the backend with the `/api` prefix stripped:

- <http://127.0.0.1:8080/api/health> → `{"status":"ok","db":"ok","rules":"0.1.0"}`
- <http://127.0.0.1:8080/api/rules>, `/api/rules/content`, `/api/catalogue`, `/api/exercises`
- <http://127.0.0.1:8080/api/docs> – OpenAPI docs (only with `APP_ENV=dev`)

Stop it with `docker compose down` (add `-v` to also delete the database volume).

**Login.** Everything except `/api/health`, the auth routes and (in dev) `/api/docs` needs a login. Registration is invite-only. For the first admin, set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` in `.env` and start the stack: the admin is created only while the user table is empty. Then remove the password variable. The admin creates invite codes on the System page (Profile → System, admins only); others register at `/register` with a code. Sessions are an HTTP-only cookie (30 days, renewed on use); set `COOKIE_SECURE=true` once the app runs on HTTPS.

The backend and database ports are not published. For debugging, publish them in a local `docker-compose.override.yml` (not committed) and run `docker compose up -d` again:

```yaml
services:
  backend:
    ports: ["127.0.0.1:8000:8000"]   # backend directly: http://127.0.0.1:8000/health
  db:
    ports: ["127.0.0.1:5432:5432"]   # for a local DB tool
```

### Assistant model (optional)

The assistant (goal suggestion, block outline, "why this exercise") needs an OpenAI-compatible model server; without it the app uses its built-in texts. `deploy/llm/docker-compose.yml` is a separate stack: Ollama with Qwen3-4B-Instruct-2507 (Q4_K_M) on the CPU, port 11434, at most 4 CPUs and 8 GB RAM by default. It is not part of vector's Compose file, so redeploying vector never restarts the model. On first start, its `model-pull` service downloads the model (about 2.5 GB) and creates `vector-qwen3-4b` with the context and thread settings. All variables are in `deploy/llm/.env.example`.

```powershell
cd deploy/llm
copy .env.example .env
docker compose up -d
docker compose logs -f model-pull
```

Point vector at it with `LLM_ENABLED=true`, `LLM_BASE_URL=http://<host>:11434/v1` and `LLM_MODEL=vector-qwen3-4b`. A CPU model is slow, so each feature has its own timeout: `LLM_SUGGEST_TIMEOUT_S` (90), `LLM_PLANNER_TIMEOUT_S` (outline, 180), `LLM_EXPLAIN_TIMEOUT_S` (60). LM Studio on a PC works the same way (`http://<pc-ip>:1234/v1` and the model id it lists). The System page shows the server type, reachability, the last check and the last call. The status is checked in the background every 60 s, so no page waits for it.

### Frontend

The frontend (`frontend/`) is a SvelteKit single-page app (static build, data from the API at runtime). Run it locally against a backend:

```powershell
cd frontend
corepack pnpm install
$env:VECTOR_API_URL = "http://127.0.0.1:8000"   # backend the dev server proxies /api to (this is the default)
corepack pnpm dev
```

Then open <http://127.0.0.1:5173/>. The Vite dev server proxies `/api/*` to `VECTOR_API_URL` and strips `/api`, like Caddy. `VECTOR_API_URL` can also be set in `frontend/.env` (not committed).

Checks (from `frontend/`): `corepack pnpm check`, `corepack pnpm lint`, `corepack pnpm test`, `corepack pnpm build`. UI text lives in `frontend/messages/en.json` (Paraglide message keys).

Training rules live in `rules/v<major>.<minor>/` (YAML). They are validated at startup; if they are invalid, the backend logs every problem and refuses to start.

**Plans.** The Plan page plans a week or a block from a goal profile (rules `goals.yaml`) with the deterministic `RulePlanner` (`backend/app/planner/`), the profile and the active equipment setup. Every plan passes the validator (`backend/app/validator/`, rules §12) before it is stored as a draft; activate it to make it its week's plan (one active plan per week; a past week becomes Done or Ended, a later one shows as Planned). "Today" is the user's day in their profile time zone (default Europe/Brussels). API: `/api/plans/generate`, `/api/blocks`, `/api/plans`, `/api/plans/current`, `/api/plans/{id}/activate`, `/api/plans/{id}/items/{item_id}/swap`.

The exercise catalogue lives in `catalogue/` (see `catalogue/README.md`). It is checked against the rules at startup (invalid → the backend refuses to start) and synced into PostgreSQL when its hash changes. Browse it in the web interface (Exercises page) or the API: <http://127.0.0.1:8080/api/catalogue>, `/api/exercises?pattern=squat&equipment=dumbbell` and `/api/exercises/goblet_squat`.

Backend lint and tests (from `backend/`):

```powershell
cd backend
uv sync
uv run ruff check
uv run ruff format --check
uv run pytest
```
