#!/usr/bin/env bash
# Add someone who may sign in, and choose what they can do.
# Usage: deploy/create-user.sh <username> <email> <role>...
# Roles: toolkit-admin (everything), or crm-read, crm-write, desk-read, ... (see README)
# The password is read from the terminal, or from standard input.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 3 ]] || { sed -n '2,5s/^# //p' "$0" >&2; exit 2; }
username="$1" email="$2"
shift 2
[[ ${#username} -ge 3 ]] || { echo "The username needs at least 3 characters." >&2; exit 2; }

if [[ -t 0 ]]; then read -rsp "Password for $username: " password; echo; else read -r password; fi

# Secrets go in through standard input, so they never show up in a process list.
printf '%s\n' "$password" | docker compose exec -T keycloak bash -c '
  set -euo pipefail
  username="$1" email="$2"; shift 2
  read -r password
  export HOME=/tmp KC_CLI_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD"
  kc() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
  trap "rm -f /tmp/kcadm.config" EXIT
  kc config credentials --server http://localhost:8080/auth --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME"
  id="$(kc create users -r mcp -i -s "username=$username" -s "email=$email" -s emailVerified=true \
        -s "firstName=$username" -s lastName=User -s enabled=true)"
  printf "{\"type\":\"password\",\"temporary\":false,\"value\":\"%s\"}" \
    "$(printf %s "$password" | sed "s/[\\\\\"]/\\\\&/g")" | kc update "users/$id/reset-password" -r mcp -n -f -
  for role in "$@"; do kc add-roles -r mcp --uid "$id" --rolename "$role"; done
' _ "$username" "$email" "$@"
echo "Created $username with: $*"
