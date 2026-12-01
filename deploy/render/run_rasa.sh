#!/usr/bin/env bash
# Launch Rasa REST on loopback. Public traffic enters only via nginx on $PORT.
set -euo pipefail

MODEL_DIR="${CMITRA_MODEL_DIR:-/var/cmitra/models}"
MODEL_FILE=""

echo "C-Mitra Rasa startup: searching for trained model..."
echo "  CMITRA_MODEL_DIR=${MODEL_DIR}"
echo "  /app/models listing:"
ls -la /app/models 2>/dev/null || echo "  (missing /app/models)"
echo "  ${MODEL_DIR} listing:"
ls -la "${MODEL_DIR}" 2>/dev/null || echo "  (missing ${MODEL_DIR})"

if [ -f "${MODEL_DIR}/cmitra-model.tar.gz" ]; then
  MODEL_FILE="${MODEL_DIR}/cmitra-model.tar.gz"
elif [ -f /app/models/cmitra-model.tar.gz ]; then
  MODEL_FILE=/app/models/cmitra-model.tar.gz
else
  MODEL_FILE="$(find "${MODEL_DIR}" /app/models -maxdepth 1 -type f -name '*.tar.gz' 2>/dev/null | head -n 1 || true)"
fi

if [ -z "${MODEL_FILE}" ] || [ ! -f "${MODEL_FILE}" ]; then
  echo "ERROR: Trained Rasa model not found inside the container."
  echo "Expected: /app/models/cmitra-model.tar.gz or ${MODEL_DIR}/cmitra-model.tar.gz"
  echo "The GitHub build must include models/cmitra-model.tar.gz (do not retrain)."
  exit 1
fi

# Basic archive sanity (catch truncated copies without dumping contents).
if ! tar -tzf "${MODEL_FILE}" >/dev/null 2>&1; then
  echo "ERROR: Model archive is not a readable tar.gz: ${MODEL_FILE}"
  exit 1
fi

FRONTEND_ORIGIN="${CMITRA_FRONTEND_ORIGIN:-}"
CORS_DEFAULT="http://127.0.0.1:8080,http://localhost:8080"
if [ -n "${FRONTEND_ORIGIN}" ]; then
  CORS_VALUE="${FRONTEND_ORIGIN},${CORS_DEFAULT}"
else
  CORS_VALUE="${CMITRA_RASA_CORS:-${CORS_DEFAULT}}"
fi

echo "Starting Rasa model=$(basename "${MODEL_FILE}") size=$(wc -c < "${MODEL_FILE}") bytes"
echo "Rasa bind=127.0.0.1:5005 cors=${CORS_VALUE}"

exec python -m rasa run \
  --enable-api \
  --cors "${CORS_VALUE}" \
  --model "${MODEL_FILE}" \
  --endpoints /app/endpoints.yml \
  --credentials /app/credentials.yml \
  --port 5005 \
  -i 127.0.0.1
