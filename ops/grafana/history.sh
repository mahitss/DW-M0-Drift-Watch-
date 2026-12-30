#!/bin/sh
# Grafana 13.4.1, local default organization. Run inside the Grafana container.
set -eu
base=http://127.0.0.1:3000
storage=$base/apis/userstorage.grafana.app/v0alpha1/namespaces/default/user-storage
marker=/tmp/driftwatch-admin-history-ready

if [ "$1" = "--health" ]; then
    curl --noproxy '*' -fsS --max-time 3 "$base/api/health" | grep -Eq '"database"[[:space:]]*:[[:space:]]*"ok"' || exit 1
    [ ! -f "$marker" ] || exit 0
    login=admin
    password=$(cat /run/secrets/grafana_password)
else
    login=$1
    IFS= read -r password
fi

# Keep the credential out of process arguments, stdout and redirects.
request() {
    printf 'Authorization: Basic %s\n' "$(printf '%s:%s' "$login" "$password" | base64 | tr -d '\n')" |
        curl --noproxy '*' --max-time 5 -sS -H @- "$@"
}
uid=$(request -f "$base/api/user" | sed -n 's/.*"uid":"\([a-zA-Z0-9_-]\+\)".*/\1/p')
[ -n "$uid" ] || exit 1
name=grafana-page-history:$uid
# Only the admin can list. Avoid a create conflict on existing volumes.
if [ "$1" = "--health" ]; then
    existing=$(request -f "$storage?fieldSelector=metadata.name%3D$name")
    if printf '%s' "$existing" | grep -Fq "\"$name\""; then
        touch "$marker"
        exit 0
    fi
fi
# Create only. A repeated invocation must never replace existing entries.
body=$(printf '{"metadata":{"name":"%s","labels":{"user":"%s","service":"grafana-page-history"}},"spec":{"data":{"history":"{\"clearedAt\":0,\"entries\":[]}"}}}' "$name" "$uid")
code=$(request -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' --data "$body" "$storage/")
case "$code" in
    201) ;;
    409) request -f -o /dev/null "$storage/$name" ;;
    *) echo "Grafana history creation returned HTTP $code" >&2; exit 1 ;;
esac
if [ "$1" = "--health" ]; then touch "$marker"; fi
