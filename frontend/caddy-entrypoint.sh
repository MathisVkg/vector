#!/bin/sh
# TASK-020: TRUSTED_PROXIES is comma-separated (like the backend's); Caddy wants spaces.
set -eu
if [ -n "${TRUSTED_PROXIES:-}" ]; then
	CADDY_TRUSTED_PROXIES=$(printf '%s' "$TRUSTED_PROXIES" | tr ',' ' ')
	export CADDY_TRUSTED_PROXIES
fi
exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
