.PHONY: demo reset check up down logs migrate revision dev worker brain scheduler test adversarial seed lint fmt psql redis-cli square square-menu square-sales square-connect sync tunnel linq-webhook linq-status web web-build web-install env-dev env-prod env-which

# ============================================================
#  make demo   ONE command. Everything. Use this on the day.
# ============================================================
demo:
	@./scripts/demo.sh

# Wipe and re-seed WITHOUT restarting. Between takes: an auction left over
# from the last attempt looks broken and cannot be narrated.
reset:
	@uv run python -m app.seed

# Pre-flight. Run this before you record, not after.
check:
	@./scripts/check.sh

up:
	docker compose up -d
	@echo "waiting for postgres + redis to report healthy..."
	@for i in $$(seq 1 30); do \
		pg=$$(docker inspect -f '{{.State.Health.Status}}' stockpot-postgres 2>/dev/null); \
		rd=$$(docker inspect -f '{{.State.Health.Status}}' stockpot-redis 2>/dev/null); \
		if [ "$$pg" = "healthy" ] && [ "$$rd" = "healthy" ]; then echo "both healthy"; exit 0; fi; \
		sleep 1; \
	done; \
	echo "TIMED OUT waiting for healthchecks"; docker compose ps; exit 1

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	uv run alembic upgrade head

revision:
	@test -n "$(m)" || (echo 'usage: make revision m="your message"'; exit 1)
	uv run alembic revision --autogenerate -m "$(m)"

dev:
	uv run uvicorn app.main:app --reload --port 8000

worker:
	uv run python -m app.workers.agents

brain:
	uv run python -m app.workers.brain

scheduler:
	uv run python -m app.workers.scheduler

test:
	uv run pytest -q

# The attack suite on its own. A failure here is a real finding, not a broken
# test — see docs/06-TESTING.md. Never weaken an assertion to make it pass.
adversarial:
	uv run pytest tests/test_adversarial.py -v

seed:
	uv run python -m app.seed

lint:
	uv run ruff check --fix .
	uv run ruff format .

fmt: lint

psql:
	docker compose exec postgres psql -U stockpot -d stockpot

redis-cli:
	docker compose exec redis redis-cli

# --- real Square data -----------------------------------------------------

square-menu:   ## push our menu into all six sandbox catalogs (idempotent)
	uv run python scripts/square-push-menu.py

square-sales:  ## ring up today's sales through the real Orders API
	uv run python scripts/square-ring-up-sales.py

square-connect: ## link the six sandbox accounts to the seeded kitchens
	uv run python scripts/square-connect.py

sync:          ## pull catalog + sales from Square into our tables
	uv run python scripts/square-connect.py --sync

square: square-menu square-sales square-connect ## menu, sales, connect, sync
	uv run python scripts/square-connect.py --sync

# --- Linq: the human in the loop ------------------------------------------

tunnel:        ## public HTTPS URL for Linq webhooks (repo-scoped token)
	ngrok start stockpot --config ./ngrok.yml

linq-webhook:  ## point Linq at the running tunnel; writes the secret to .env
	uv run python scripts/linq-register-webhook.py --replace

linq-status:   ## what is registered, and is the number healthy
	uv run python scripts/linq-status.py

# --- the web app ----------------------------------------------------------

web:           ## Next.js dev server on :3000 (needs `make demo` running)
	cd web && npm run dev

web-build:     ## production build — run this before deploying
	cd web && npm run build

web-install:   ## first-time setup
	cd web && npm install

# --- which environment am I pointed at? -----------------------------------
#
# `.env` is the file the app reads. These copy one of the two real configs
# into place, so there is never ambiguity about which is live.

env-dev:       ## point at local Postgres + Redis (needs `make up`)
	@test -f .env.dev || { echo "  no .env.dev — cp .env.dev.example .env.dev and fill it in"; exit 1; }
	@cp .env.dev .env && echo "  .env <- .env.dev   (local)"

env-prod:      ## point at Supabase + Upstash
	@test -f .env.prod || { echo "  no .env.prod — cp .env.prod.example .env.prod and fill it in"; exit 1; }
	@cp .env.prod .env && echo "  .env <- .env.prod  (cloud)"

env-which:     ## which datastores is .env pointing at right now?
	@uv run python -c "from app.config import get_settings as g, describe_dsn as d; s=g(); print('  env     ', s.env); print('  database', d(s.database_url)); print('  redis   ', d(s.redis_url))"
