#!/usr/bin/env bash
# Verify LAOP's network exposure. Read-only.
#
#   scripts/check_exposure.sh                      # on the host (WSL): local binding checks
#   scripts/check_exposure.sh <host-or-ip> [url]   # from another device (e.g. laptop):
#        <host-or-ip>  tailnet IP or LAN IP of the host: raw ports must be unreachable
#        [url]         the tailscale serve URL, e.g. https://box.tailXXXX.ts.net
#
# Set LAOP_API_TOKEN to also check that a valid token is accepted.
# Exit status is non-zero if any check fails.
set -u
fail=0
ok()  { printf '  PASS  %s\n' "$1"; }
bad() { printf '  FAIL  %s\n' "$1"; fail=1; }
code() { curl -s -m 10 -o /dev/null -w '%{http_code}' "$@"; }

if [[ $# -eq 0 ]]; then
  echo "== Local listeners (must be loopback only)"
  for port in 8000 11434 5432; do
    addrs=$(ss -ltnH "sport = :$port" 2>/dev/null | awk '{print $4}')
    if [[ -z "$addrs" ]]; then echo "  ----  :$port not listening"; continue; fi
    if echo "$addrs" | grep -qvE '^(127\.0\.0\.1|\[::1\]):'; then
      bad ":$port bound to $(echo "$addrs" | tr '\n' ' ')"
    else
      ok ":$port loopback only"
    fi
  done
  exit $fail
fi

host=$1
url=${2:-}
echo "== Raw ports on $host (must be unreachable)"
for port in 8000 11434 5432; do
  if curl -s -m 4 -o /dev/null "http://$host:$port/"; then bad "$host:$port reachable"; else ok "$host:$port unreachable"; fi
done

if [[ -n "$url" ]]; then
  url=${url%/}
  echo "== Gateway at $url"
  c=$(code "$url/health");                                            [[ $c == 200 ]] && ok "/health -> 200" || bad "/health -> $c"
  c=$(code "$url/v1/models");                                         [[ $c == 401 ]] && ok "no token -> 401" || bad "no token -> $c"
  c=$(code -H 'Authorization: Bearer wrong-token' "$url/v1/models");  [[ $c == 401 ]] && ok "bad token -> 401" || bad "bad token -> $c"
  if [[ -n "${LAOP_API_TOKEN:-}" ]]; then
    c=$(code -H "Authorization: Bearer $LAOP_API_TOKEN" "$url/v1/models")
    [[ $c == 200 ]] && ok "valid token -> 200" || bad "valid token -> $c"
  fi
fi
exit $fail
