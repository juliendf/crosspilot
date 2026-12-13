.PHONY: dev up down build logs shell-backend shell-frontend test test-cov test-v

# ── Local dev (hot-reload) ────────────────────────────────────
dev: up

up:
	docker compose -f docker-compose.dev.yml up -d

down:
	docker compose -f docker-compose.dev.yml down

build:
	docker compose -f docker-compose.dev.yml build

logs:
	docker compose -f docker-compose.dev.yml logs -f

shell-backend:
	docker compose -f docker-compose.dev.yml exec backend bash

shell-frontend:
	docker compose -f docker-compose.dev.yml exec frontend sh

# ── Testing ──────────────────────────────────────────────────
test:
	cd backend && python -m pytest

test-v:
	cd backend && python -m pytest -v

test-cov:
	cd backend && python -m pytest --cov=. --cov-report=term-missing --cov-report=html
