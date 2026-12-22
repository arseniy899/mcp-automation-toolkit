#!/usr/bin/env bash
# Get a Let's Encrypt certificate for the host in PUBLIC_BASE_URL, or renew it when it is due.
# Needs the stack running, the domain pointing here, and port 80 open. Safe to run every day.
# Extra arguments go to certbot, for example --staging for a trial run.
set -euo pipefail
cd "$(dirname "$0")/.."

setting() { sed -n "s|^$1=||p" .env | tail -n 1; }
host="$(setting PUBLIC_BASE_URL | sed -E 's|^https://([^:/]+).*|\1|')"
email="$(setting ACME_EMAIL)"
[[ "$host" == *.* && ! "$host" =~ ^[0-9.]+$ ]] || { echo "PUBLIC_BASE_URL needs a real domain, not '$host'." >&2; exit 1; }
[[ -n "$email" ]] || { echo "Set ACME_EMAIL in .env first." >&2; exit 1; }

# The hook runs only when there is a new certificate.
docker compose run --rm certbot certonly --webroot --webroot-path /var/www/acme \
  --non-interactive --agree-tos --email "$email" --domain "$host" --keep-until-expiring \
  --deploy-hook 'cp -L "$RENEWED_LINEAGE/fullchain.pem" "$RENEWED_LINEAGE/privkey.pem" /certs/' \
  "$@"
docker compose exec -T nginx nginx -s reload
