#!/usr/bin/env bash
# Save users, permissions and all server data to one file, while everything keeps running.
# Usage: deploy/backup.sh [folder]     (default: ./backups)
# Keep a copy of .env with it: the passwords in there are not in the backup.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
folder="${1:-backups}"
mkdir -p "$folder"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

docker compose exec -T postgres pg_dump -U keycloak keycloak > "$work/keycloak.sql"
for server in crm desk triage outbox; do
  docker compose exec -T "$server" tar -C /data -cf - . > "$work/$server.tar"
done
file="$folder/mcp-toolkit-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
tar -C "$work" -czf "$file" .
echo "$file"
