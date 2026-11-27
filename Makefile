# Atalhos (Linux/macOS/WSL). No Windows PowerShell use scripts\test.ps1.
COMPOSE ?= docker compose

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
	$(COMPOSE) run --rm --no-deps app sh -c 'MOODUO_TEST_ADMIN_DATABASE_URL="$$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -q'

# Sem Docker: usa MOODUO_TEST_ADMIN_DATABASE_URL ou o pacote pgserver (Postgres embutido)
test-local:
	python -m pytest -q

reset:
	$(COMPOSE) down -v
