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

- <http://127.0.0.1:8080/api/health> → `{"status":"ok","db":"ok","rules":"0.5.2","version":"0.20.0"}`
- <http://127.0.0.1:8080/api/rules>, `/api/rules/content`, `/api/catalogue`, `/api/exercises`
- <http://127.0.0.1:8080/api/docs> – OpenAPI docs (only with `APP_ENV=dev`)

Stop it with `docker compose down` (add `-v` to also delete the database volume).

**Login.** Everything except `/api/health`, the auth routes and (in dev) `/api/docs` needs a login. Registration is invite-only. For the first admin, set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` in `.env` and start the stack: the admin is created only while the user table is empty. Then remove the password variable. The admin creates invite links on the System page (Profile → System, admins only): one use, 7 days, stored only as a hash. The new user opens the link and signs up. A forgotten password: System → Users → "Create reset link" (one use, 1 hour). Links start with `PUBLIC_URL` (e.g. `https://vector.nebulab.fyi`); empty = the browser's own address (local development). A closed account (Profile → Delete my account) is disabled at once and deleted with all its data after 7 days; the admin can restore it until then. **Email (optional).** With `SMTP_HOST` and `MAIL_FROM` set, vector mails invite links (when the invite has an address), "Forgot password?" reset links, and notices when a password is changed or an account closed; System → Email shows the status and sends a test mail. Without them, everything works the same and the admin copies the links. Sessions are an HTTP-only, SameSite=Lax cookie (30 days, renewed on use). `COOKIE_SECURE=auto` (default) marks it `Secure` on HTTPS requests (as seen through a trusted proxy) and not on plain HTTP on the LAN.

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

## Running on the NAS

vector runs as a Portainer stack. Only `web` (Caddy) publishes a port (`WEB_PORT`, e.g. 3010); the backend, the database and the backup service are reachable only inside the stack network. All variables are in `.env.example`.

### Reverse proxies and Cloudflare Access

The intended setup: `https://vector.nebulab.fyi` through Cloudflare (proxied, SSL "Full (strict)", an Access application with a one-time email code), the router forwarding 80/443 to Nginx Proxy Manager (NPM), and NPM proxying to the NAS (`192.168.0.148:3010`). vector works three ways: through Cloudflare (the Access token is checked), at home through NPM, and directly on the LAN over HTTP.

- `TRUSTED_PROXIES` – the proxies whose `X-Forwarded-For` / `X-Forwarded-Proto` are believed (default: the private ranges, i.e. NPM and Caddy). The client IP (login limits, logs, System page) is the first untrusted hop from the right; `CF-Connecting-IP` is used only when that hop is a Cloudflare address (`REAL_IP_HEADER=auto`). Headers from any other peer are ignored.
- `PUBLIC_URL` – the address users open (e.g. `https://vector.nebulab.fyi`); invite and reset links start with it.
- `SMTP_HOST`, `SMTP_PORT` (587 = STARTTLS, 465 = TLS), `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`, `MAIL_REPLY_TO` – email through any SMTP server (Brevo: `smtp-relay.brevo.com`, the SMTP login and an SMTP key); empty `SMTP_HOST` = email off. Mails with a link also need `PUBLIC_URL`.
- `ALLOWED_HOSTS` – the host names vector answers to (e.g. `vector.nebulab.fyi,192.168.0.148,localhost`); any other `Host` gets 400.
- `CF_ACCESS_TEAM_DOMAIN` / `CF_ACCESS_AUD` – when both are set, every request from outside `LAN_RANGES` must carry a valid Access token (RS256, checked against the team's public keys, audience, issuer and expiry); without one it gets 403 "Open vector through vector.nebulab.fyi". The LAN keeps working without Access. When the Access session expires, the app keeps the offline queue and shows "Your secure sign-in expired. Reload to continue."
- `REQUIRE_CLOUDFLARE=true` – outside traffic only through Cloudflare: a request from outside `LAN_RANGES` is accepted only when the hop that reached NPM is a Cloudflare address (the same check that makes `CF-Connecting-IP` believable); otherwise 403 "Open vector through …". This closes the path that skips Cloudflare (the public IP with `Host: vector.nebulab.fyi`), so Cloudflare's own rules (country rule, Access) can't be bypassed. LAN access (`http://<nas-ip>:3010`) and the local DNS override through NPM keep working. Cloudflare's ranges are built in (`CLOUDFLARE_RANGES` in `backend/app/security/net.py`, from <https://www.cloudflare.com/ips/>); update them if Cloudflare publishes new ones. Works with or without Access.
- **NPM:** set the default site to "No response (444)", so requests that don't name a configured host get nothing. Proxy host `vector.nebulab.fyi` → `http://192.168.0.148:3010`, websockets on, a Let's Encrypt (or Cloudflare origin) certificate, "Force SSL".
- Caddy adds the security headers (CSP, `X-Content-Type-Options`, `Referrer-Policy: same-origin`, `Permissions-Policy`, `frame-ancestors 'none'`, and HSTS only on HTTPS requests from a trusted proxy).
- Logins are limited per IP and per account: after 3 failures each attempt waits longer (up to 60 s); 10 failures in 15 minutes lock that IP / account for 15 minutes. Invite-code guessing and account deletion are limited the same way. The counters are in memory (one backend worker), so a restart clears them.

### Backups

The `backup` service dumps the database every night at `BACKUP_TIME` (default 03:30, `BACKUP_TZ` Europe/Brussels) in `pg_dump` custom format and keeps 7 daily + 4 weekly copies in `BACKUP_PATH` (or the named volume `backups`). The System page shows the last backup. A manual backup (kept apart, the last 5):

```powershell
docker exec <stack>-backup-1 backup.sh run manual
```

Restore (drill first, into a temporary Postgres container):

```powershell
docker run -d --name vector-restore-test --network <stack>_default -e POSTGRES_PASSWORD=restore -v <BACKUP_PATH>:/backups:ro postgres:16
docker exec vector-restore-test createdb -U postgres vector
docker exec vector-restore-test pg_restore -U postgres -d vector --no-owner --exit-on-error /backups/daily/<file>.dump
docker exec vector-restore-test psql -U postgres -d vector -c "select version_num from alembic_version; select count(*) from set_logs;"
docker rm -f vector-restore-test
```

Swap only after the drill worked: back up the current state, stop `backend` and `web`, `dropdb` / `createdb` the database in the `db` container, `pg_restore` the dump into it, start `backend` and `web` again (migrations run at start), check the System page.

### Updating

1. Manual backup (above); note the version on the System page.
2. Portainer → Stacks → vector → pull and redeploy. Volumes are kept.
3. Migrations run when the backend starts (`alembic upgrade head`); a failed migration stops the backend (see `docker logs <stack>-backend-1`).
4. Check the System page (app and rules version, last backup, recent server errors) and do a smoke test: Today loads, log / edit / delete a set, open a plan and a swap sheet.
5. Rollback: redeploy the previous version; if the update had a migration, restore the manual backup first.

Every container's log is rotated (`LOG_MAX_SIZE` 10m × `LOG_MAX_FILES` 3).
