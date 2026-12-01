#!/usr/bin/env bash
# Launch Rasa REST on loopback only from nginx's perspective (container-local :5005).
set -euo pipefail

MODEL_DIR="${CMITRA_MODEL_DIR:-/var/cmitra/models}"
MODEL_FILE=""

if [ -f "${MODEL_DIR}/cmitra-model.tar.gz" ]; then
  MODEL_FILE="${MODEL_DIR}/cmitra-model.tar.gz"
elif [ -f /app/models/cmitra-model.tar.gz ]; then
  MODEL_FILE=/app/models/cmitra-model.tar.gz
else
  # Prefer newest tar in model dirs (authorized drop without renaming).
  MODEL_FILE="$(find "${MODEL_DIR}" /app/models -maxdepth 1 -type f -name '*.tar.gz' 2>/dev/null | head -n 1 || true)"
fi

if [ -z "${MODEL_FILE}" ] || [ ! -f "${MODEL_FILE}" ]; then
  echo "ERROR: Trained Rasa model not found."
  echo "Place cmitra-model.tar.gz on the Render persistent disk at ${MODEL_DIR}/"
  echo "or bake it into the image via an authorized Docker build context."
  echo "Do not retrain as part of deployment."
  exit 1
fi

FRONTEND_ORIGIN="${CMITRA_FRONTEND_ORIGIN:-}"
CORS_DEFAULT="http://127.0.0.1:8080,http://localhost:8080"
if [ -n "${FRONTEND_ORIGIN}" ]; then
  CORS_VALUE="${FRONTEND_ORIGIN},${CORS_DEFAULT}"
else
  CORS_VALUE="${CMITRA_RASA_CORS:-${CORS_DEFAULT}}"
fi

echo "Starting Rasa with model=${MODEL_FILE} cors=${CORS_VALUE}"
# Bind 127.0.0.1 so only the nginx entrypoint (Render PORT) is public.
exec python -m rasa run \
  --enable-api \
  --cors "${CORS_VALUE}" \
  --model "${MODEL_FILE}" \
  --endpoints /app/endpoints.yml \
  --credentials /app/credentials.yml \
  --port 5005 \
  -i 127.0.0.1
