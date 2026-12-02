FROM python:3.11-slim
# BACKEND=gguf (default, small, CPU-friendly) or BACKEND=transformers (merged HF model; larger image)
ARG BACKEND=gguf
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 curl && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 app
WORKDIR /srv
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt && \
    if [ "$BACKEND" = "gguf" ]; then pip install --no-cache-dir -r requirements-gguf.txt \
         --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu; \
    else pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
         pip install --no-cache-dir -r requirements-hf.txt; fi
COPY app app
COPY scripts scripts
RUN mkdir -p models data && chown -R app:app /srv
USER app
ENV BACKEND=${BACKEND} PORT=8000 HF_HOME=/srv/models/.hf-cache
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD curl -fsS http://localhost:${PORT}/api/health || exit 1
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers"]
