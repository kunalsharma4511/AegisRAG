# One image for the API, the ingestion worker and the migration job (only the command differs).
# Build context is the repository root (see docker-compose.yml).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf FASTEMBED_CACHE_PATH=/opt/fastembed RERANK_CACHE_DIR=/opt/flashrank \
    DOCLING_ARTIFACTS_PATH=/opt/docling-models

# libraries needed by OpenCV (used by Docling's layout/OCR stack)
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first (cached until pyproject.toml changes).
# torch and torchvision MUST come from the same index and be installed together: the CPU-only torch
# (small) paired with torchvision from PyPI breaks with "operator torchvision::nms does not exist".
# The versions are then frozen as constraints so the next install cannot silently replace them.
COPY backend/pyproject.toml /tmp/pyproject.toml
RUN pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu \
 && pip freeze | grep -iE '^(torch|torchvision)==' > /tmp/constraints.txt \
 && python -c "import tomllib; print('\n'.join(tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']))" > /tmp/requirements.txt \
 && pip install -c /tmp/constraints.txt -r /tmp/requirements.txt \
 && python -c "import torch, torchvision; print('torch', torch.__version__, '| torchvision', torchvision.__version__)"

# Must match SPACY_MODEL at runtime (docker-compose passes the same value to both)
ARG SPACY_MODEL=en_core_web_lg
RUN python -m spacy download ${SPACY_MODEL}

# Fail the BUILD (not the first request) if any ML library cannot be imported
RUN python -c "import torch, torchvision, transformers, sentence_transformers, fastembed, flashrank, llm_guard, presidio_analyzer, docling; print('all imports ok')"

# Bake the ML models into the image so containers start without downloading anything
COPY backend/scripts/prefetch_models.py /tmp/prefetch_models.py
RUN python /tmp/prefetch_models.py

# The model caches must exist AND be writable by the non-root user, even if a prefetch step above only
# warned (otherwise that library cannot create its cache directory at runtime and crashes the app).
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /data/uploads /opt/hf /opt/fastembed /opt/flashrank /opt/docling-models \
 && chown -R app:app /data /opt/hf /opt/fastembed /opt/flashrank /opt/docling-models

COPY --chown=app:app backend/ /app/
USER app
EXPOSE 8000

# One uvicorn worker per container: each loads ~3 GB of models. Scale with replicas, not workers.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
