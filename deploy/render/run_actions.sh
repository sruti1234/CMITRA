#!/usr/bin/env bash
# Action server must stay on loopback so Render does not treat :5055 as the public port.
set -euo pipefail
export SANIC_HOST=127.0.0.1
export PYTHONUNBUFFERED=1
echo "Starting action server on ${SANIC_HOST}:5055"
exec python -m rasa run actions --actions actions --port 5055
