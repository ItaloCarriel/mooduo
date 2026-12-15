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
	. scripts/_papel_teste.sh && . scripts/_imagem_teste.sh && $(COMPOSE) up -d db && \
		$(COMPOSE) run --rm --no-deps -e MOODUO_TEST_DB_USER -e MOODUO_TEST_DB_PASSWORD \
		app sh -c 'MOODUO_TEST_ADMIN_DATABASE_URL="$$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -q'

# Sem Docker: usa MOODUO_TEST_ADMIN_DATABASE_URL ou o pacote pgserver (Postgres embutido).
# O papel de teste (MOODUO_TEST_DB_USER/MOODUO_TEST_DB_PASSWORD) vem do ambiente ou do .env.
test-local:
	. scripts/_papel_teste.sh && python -m pytest -q

reset:
	$(COMPOSE) down -v
