#!/usr/bin/env bash
# First-time setup: .env with random passwords, and a self-signed certificate if there is none.
# Usage: deploy/init.sh [https://mcp.example.com]
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -e .env ]]; then
  echo ".env exists, leaving it alone."
else
  umask 077
  url="${1:-https://localhost}"
  sed -e "s|^PUBLIC_BASE_URL=.*|PUBLIC_BASE_URL=${url%/}|" \
      -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
      -e "s|^KEYCLOAK_ADMIN_PASSWORD=.*|KEYCLOAK_ADMIN_PASSWORD=$(openssl rand -hex 24)|" \
      .env.example > .env
  echo "Created .env."
fi

if [[ -e deploy/certs/fullchain.pem ]]; then
  echo "A certificate exists, leaving it alone."
else
  host="$(sed -n 's|^PUBLIC_BASE_URL=https://\([^:/]*\).*|\1|p' .env)"
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=$host" \
    -addext "subjectAltName=DNS:$host,DNS:localhost,IP:127.0.0.1" \
    -keyout deploy/certs/privkey.pem -out deploy/certs/fullchain.pem 2>/dev/null
  chmod 644 deploy/certs/fullchain.pem
  echo "Created a self-signed certificate for $host. Replace it before real use (see README)."
fi
