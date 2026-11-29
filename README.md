# vector

Self-hosted training planner: creates, plans and suggests workouts for a day, a week or a period, based on the user's goal, profile and the equipment available.

Code name: `vector`

## Principles

- **Hybrid design** – deterministic code builds and validates every plan; the LLM only translates (text → parameters, plan → explanation).
- **Nothing invented** – every exercise comes from the curated exercise database.
- **Always valid** – every plan passes the validator before it is shown; a template-based fallback exists for every LLM step.
- **Swappable planner** – `RulePlanner` first, `LLMPlanner` later behind the same interface.

## Development

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/) and [uv](https://docs.astral.sh/uv/) (uv installs Python 3.12 itself).

Start the stack (PostgreSQL + backend, migrations run on startup):

```powershell
copy .env.example .env
docker compose up -d
```

Check it: open <http://127.0.0.1:8000/health> → `{"status":"ok","db":"ok","rules":"0.1.0"}`, and <http://127.0.0.1:8000/rules> for the loaded rule version and hash.
Stop it with `docker compose down` (add `-v` to also delete the database volume).

The database port is not published. To reach it temporarily with a local DB tool, add `ports: ["127.0.0.1:5432:5432"]` under `db` in a local `docker-compose.override.yml` (not committed) and run `docker compose up -d` again.

Training rules live in `rules/v<major>.<minor>/` (YAML). They are validated at startup; if they are invalid, the backend logs every problem and refuses to start.

The exercise catalogue lives in `catalogue/` (see `catalogue/README.md`). It is checked against the rules at startup (invalid → the backend refuses to start) and synced into PostgreSQL when its hash changes. Browse it at <http://127.0.0.1:8000/catalogue>, `/exercises?pattern=squat&equipment=dumbbell` and `/exercises/goblet_squat`.

Lint and tests (from `backend/`):

```powershell
cd backend
uv sync
uv run ruff check
uv run ruff format --check
uv run pytest
```
