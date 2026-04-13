FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MEMPALACE_HOME=/root/.mempalace \
    MEMPALACE_PALACE_PATH=/root/.mempalace/palace

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --only-binary :all: \
        "chromadb==1.5.7" \
        "pyyaml>=6.0,<7" \
        mcp-proxy

COPY pyproject.toml README.md ./
COPY mempalace ./mempalace

RUN pip install --no-deps -e .

RUN mkdir -p /root/.mempalace

CMD ["python3", "-m", "mempalace.mcp_server"]
