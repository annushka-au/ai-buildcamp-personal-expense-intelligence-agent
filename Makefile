.PHONY: help install app api frontend watch test test-judge \
        db-schema db-seed db-reset docker-up docker-seed docker-down \
        evals eval-retrieval eval-feedback lint

help:
	@echo "Setup"
	@echo "  make install        uv sync"
	@echo ""
	@echo "Run (local, needs PostgreSQL - see README's \"Database\" section)"
	@echo "  make app            Streamlit app (localhost:8501)"
	@echo "  make api            FastAPI (localhost:8000)"
	@echo "  make frontend       React dev server (localhost:5173)"
	@echo "  make watch          watch_ingestion.py - auto-process data/stage/bank_statements/"
	@echo ""
	@echo "Database"
	@echo "  make db-schema      apply db/schema.sql + db/staging.sql"
	@echo "  make db-seed        seed demo data (real OpenAI embedding calls)"
	@echo "  make db-reset       destructive: reset_and_seed() demo households"
	@echo ""
	@echo "Docker (the whole stack - see README's \"Docker\" section)"
	@echo "  make docker-up      docker compose up -d (db, api, app, frontend, watcher, mailpit)"
	@echo "                      app :18501  api :18000  frontend :15173  db :15432  mailpit :18025"
	@echo "                      (offset from local-dev ports so both can run at once)"
	@echo "  make docker-seed    docker compose --profile seed run --rm seed"
	@echo "  make docker-down    docker compose down"
	@echo ""
	@echo "Testing and evaluation"
	@echo "  make test           full pytest suite"
	@echo "  make test-judge     just the LLM-judge test, verbose"
	@echo "  make evals          evals/run_scenarios.py + evals/judge.py + evals/measure_alignment.py"
	@echo "  make eval-retrieval evals/retrieval_eval.py (Hit Rate/MRR comparison)"
	@echo "  make eval-feedback  evals/build_from_feedback.py (needs LOGFIRE_READ_TOKEN)"

install:
	uv sync

app:
	uv run streamlit run app.py

api:
	uv run uvicorn api:app --reload

frontend:
	cd frontend && npm install && npm run dev

watch:
	uv run python watch_ingestion.py

db-schema:
	psql "$$DATABASE_URL" -f db/schema.sql
	psql "$$DATABASE_URL" -f db/staging.sql

db-seed:
	uv run python db/seed_expenses.py

db-reset:
	uv run python3 -c "from db.seed_expenses import reset_and_seed; reset_and_seed()"

docker-up:
	docker compose up -d

docker-seed:
	docker compose --profile seed run --rm seed

docker-down:
	docker compose down

test:
	uv run python -m pytest -q

test-judge:
	uv run pytest -v -s tests/test_judge.py

evals:
	uv run python evals/run_scenarios.py
	uv run python evals/judge.py
	uv run python evals/measure_alignment.py

eval-retrieval:
	uv run python evals/retrieval_eval.py

eval-feedback:
	uv run python evals/build_from_feedback.py
