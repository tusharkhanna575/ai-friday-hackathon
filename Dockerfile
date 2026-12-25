FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Locked versions, but with CPU-only PyTorch: the default Linux build pulls
# several GB of CUDA libraries this app never uses.
RUN uv export --frozen --no-dev --no-hashes --no-emit-project -o all.txt \
 && grep -vE '^(torch|nvidia-|cuda-|triton)' all.txt > requirements.lock \
 && TORCH=$(sed -nE 's/^torch==([0-9.]+).*/\1/p' all.txt | head -1) \
 && uv venv /venv \
 && uv pip install --python /venv --index-url https://download.pytorch.org/whl/cpu "torch==$TORCH" \
 && uv pip install --python /venv -r requirements.lock
# Bake the embedding model in, so startup needs no download.
ENV HF_HOME=/models
RUN /venv/bin/python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

FROM python:3.12-slim
RUN useradd --uid 10001 --no-create-home app && mkdir /data && chown app /data
WORKDIR /app
COPY --from=build /venv /venv
COPY --from=build /models /models
COPY backend backend
COPY frontend frontend
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 HF_HOME=/models HF_HUB_OFFLINE=1 \
    APP_ENV=production DATA_DIR=/data
USER app
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/ready', timeout=4)"]
# One worker: the chat rate limit and the ML model are held per process.
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
