# Atalhos (Linux/macOS/WSL). No Windows PowerShell use scripts\test.ps1.
COMPOSE ?= docker compose
TEST_URL = postgresql://postgres:postgres@db:5432/postgres

.PHONY: up down logs test test-local reset

up:
	$(COMPOSE) up --build -d
	@echo "Mooduo em http://localhost:8080  ·  nuvem simulada em http://localhost:8090"

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f app cloud

test:
	$(COMPOSE) up -d db
	$(COMPOSE) run --rm --no-deps -e MOODUO_TEST_ADMIN_DATABASE_URL=$(TEST_URL) app python -m pytest -q

# Sem Docker: usa MOODUO_TEST_ADMIN_DATABASE_URL ou o pacote pgserver (Postgres embutido)
test-local:
	python -m pytest -q

reset:
	$(COMPOSE) down -v
