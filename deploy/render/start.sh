#!/usr/bin/env bash
# Render entrypoint: prepare volumes, render nginx on $PORT, supervise processes.
set -euo pipefail

cd /app

PORT="${PORT:-10000}"
export PORT

DATA_DIR="${CMITRA_DATA_DIR:-/var/cmitra/data}"
MODEL_DIR="${CMITRA_MODEL_DIR:-/var/cmitra/models}"
mkdir -p "${DATA_DIR}" "${MODEL_DIR}" /var/log/cmitra \
  "${DATA_DIR}/secure_storage/officer_drafts" \
  "${DATA_DIR}/secure_storage/officer_drafts/fixtures" \
  "${DATA_DIR}/secure_storage/officer_drafts/rfai"

# Persistent disk mounts can hide image files under /var/cmitra. Always keep the
# baked trained model available under /app/models and restore onto the disk if needed.
if [ ! -f /app/models/cmitra-model.tar.gz ]; then
  echo "ERROR: /app/models/cmitra-model.tar.gz missing from image — cannot start Rasa."
  exit 1
fi
if [ ! -f "${MODEL_DIR}/cmitra-model.tar.gz" ]; then
  echo "Restoring trained model onto ${MODEL_DIR} from image..."
  cp /app/models/cmitra-model.tar.gz "${MODEL_DIR}/cmitra-model.tar.gz"
fi
echo "Model present: /app/models/cmitra-model.tar.gz ($(wc -c < /app/models/cmitra-model.tar.gz) bytes)"

# Persist SQLite token DB across restarts when a Render disk is mounted at DATA_DIR.
if [ ! -e /app/complaints.db ]; then
  touch "${DATA_DIR}/complaints.db"
  ln -sfn "${DATA_DIR}/complaints.db" /app/complaints.db
elif [ ! -L /app/complaints.db ] && [ -f /app/complaints.db ]; then
  # Ephemeral container file — move once onto the data volume when possible.
  if [ -d "${DATA_DIR}" ] && [ ! -f "${DATA_DIR}/complaints.db" ]; then
    mv /app/complaints.db "${DATA_DIR}/complaints.db"
    ln -sfn "${DATA_DIR}/complaints.db" /app/complaints.db
  fi
fi

# Persist secure draft root (fixtures may be copied from image).
if [ -d /app/secure_storage/officer_drafts ] && [ ! -L /app/secure_storage/officer_drafts ]; then
  if [ ! -f "${DATA_DIR}/secure_storage/officer_drafts/README.txt" ]; then
    cp -a /app/secure_storage/officer_drafts/. "${DATA_DIR}/secure_storage/officer_drafts/" || true
  fi
  rm -rf /app/secure_storage/officer_drafts
  ln -sfn "${DATA_DIR}/secure_storage/officer_drafts" /app/secure_storage/officer_drafts
fi

# Prefer secret-file path for Google credentials when Render mounts it.
if [ -z "${GOOGLE_SERVICE_ACCOUNT_FILE:-}" ]; then
  for candidate in \
      /etc/secrets/google_service_account.json \
      /etc/secrets/credentials.json \
      /var/cmitra/secrets/google_service_account.json
  do
    if [ -f "${candidate}" ]; then
      export GOOGLE_SERVICE_ACCOUNT_FILE="${candidate}"
      break
    fi
  done
fi

# Restrict gateway CORS to the Vercel frontend when provided.
if [ -n "${CMITRA_FRONTEND_ORIGIN:-}" ]; then
  export DOCUMENT_GATEWAY_CORS_ORIGINS="${DOCUMENT_GATEWAY_CORS_ORIGINS:-${CMITRA_FRONTEND_ORIGIN}}"
fi

# Ensure action endpoint points at the private loopback action server.
if [ -f /app/endpoints.yml ]; then
  printf '%s\n' 'action_endpoint:' '  url: "http://127.0.0.1:5055/webhook"' > /app/endpoints.yml
fi

# Render nginx config from template using PORT.
export PORT
envsubst '${PORT}' < /app/deploy/render/nginx.conf.template > /etc/nginx/nginx.conf

# Make helper scripts executable (Windows checkouts may drop +x).
chmod +x \
  /app/deploy/render/start.sh \
  /app/deploy/render/run_rasa.sh \
  /app/deploy/render/run_actions.sh \
  /app/deploy/render/healthcheck.py || true

echo "C-Mitra Render entrypoint ready (public PORT=${PORT})."
echo "Internal loopback only: rasa=127.0.0.1:5005 actions=127.0.0.1:5055 gateway=127.0.0.1:5056"
echo "SANIC_HOST=${SANIC_HOST:-127.0.0.1} (action server must not bind 0.0.0.0)"
export SANIC_HOST=127.0.0.1
exec /usr/bin/supervisord -c /app/deploy/render/supervisord.conf
