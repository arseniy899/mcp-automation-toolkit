#!/usr/bin/env bash
# Replace all users and server data with those from a backup. The stack must be running,
# with the same .env as when the backup was made.
# Usage: deploy/restore.sh <backup.tar.gz> --yes
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -eq 2 && "$2" == "--yes" ]] || { sed -n '2,4s/^# //p' "$0" >&2; exit 2; }
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -C "$work" -xzf "$1"
for part in keycloak.sql crm.tar desk.tar triage.tar outbox.tar; do
  [[ -s "$work/$part" ]] || { echo "$1 is not a complete backup: $part is missing." >&2; exit 1; }
done

docker compose stop keycloak
docker compose exec -T postgres dropdb -U keycloak --force --if-exists keycloak
docker compose exec -T postgres createdb -U keycloak keycloak
docker compose exec -T postgres psql -U keycloak -d keycloak -q -v ON_ERROR_STOP=1 < "$work/keycloak.sql" > /dev/null
for server in crm desk triage outbox; do
  docker compose exec -T "$server" sh -c 'find /data -mindepth 1 -delete && tar -C /data -xf -' < "$work/$server.tar"
done
docker compose up -d --wait keycloak
echo "Restored $1."
