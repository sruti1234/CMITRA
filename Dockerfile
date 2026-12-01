# C-Mitra backend for Render Web Service (Docker).
# Python 3.10 + Rasa 3.6.21 — matches local approved stack. Do not retrain here.
FROM python:3.10-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CMITRA_HOME=/app \
    CMITRA_DATA_DIR=/var/cmitra/data \
    CMITRA_MODEL_DIR=/var/cmitra/models \
    DOCUMENT_GATEWAY_HOST=127.0.0.1 \
    DOCUMENT_GATEWAY_PORT=5056

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        gettext-base \
        nginx \
        supervisor \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies before copying application code (better layer cache).
COPY requirements.txt /app/requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r /app/requirements.txt \
    && python -m pip install "python-dotenv>=1.0.0,<2"

# Application source (secrets and citizen data excluded via .dockerignore).
COPY . /app

# Fail the image build if the approved trained model is missing from build context.
# Do not retrain here — the existing cmitra-model.tar.gz must be present in Git/build.
RUN mkdir -p /var/cmitra/data /var/cmitra/models /var/log/cmitra \
    && test -f /app/models/cmitra-model.tar.gz \
    && cp /app/models/cmitra-model.tar.gz /var/cmitra/models/cmitra-model.tar.gz \
    && tar -tzf /var/cmitra/models/cmitra-model.tar.gz >/dev/null \
    && chmod +x \
         /app/deploy/render/start.sh \
         /app/deploy/render/run_rasa.sh \
         /app/deploy/render/run_actions.sh \
         /app/deploy/render/healthcheck.py \
    && echo "Baked model OK: $(wc -c < /app/models/cmitra-model.tar.gz) bytes"

# Only the nginx entrypoint should be reachable; Render maps $PORT.
EXPOSE 10000

CMD ["/app/deploy/render/start.sh"]
