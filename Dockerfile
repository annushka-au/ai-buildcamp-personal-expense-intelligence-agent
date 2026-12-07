FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Dependencies first, so code-only changes don't bust the dependency layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY agent.py api.py app.py bank_statement.py dashboard_style.py \
     embeddings.py guardrails.py ingest.py notifications.py \
     stage_scanner.py watch_ingestion.py ./
COPY pages/ ./pages/
COPY views/ ./views/
COPY assets/ ./assets/
COPY db/ ./db/
COPY data/ ./data/

ENV PATH="/app/.venv/bin:$PATH"
# db/seed_expenses.py does `from embeddings import ...`, resolved relative
# to the script's own directory by default - this makes /app (where
# embeddings.py actually lives) importable regardless of which subfolder
# a script is run from, the same role PYTHONPATH=. plays locally.
ENV PYTHONPATH=/app

# Call the venv's binaries directly, not `uv run` - `uv run` re-syncs
# (and without --no-dev, re-adds the dev group, e.g. pulling in Jupyter)
# on every container start, which is both slow and pointless once the
# image already has the exact environment `uv sync` built at image-build
# time.
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
