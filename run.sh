#!/usr/bin/env bash
# Rebuild the image with the current config, validate it, restart, verify headers.
set -euo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-8080}"

# Use plain "docker" if we have access, otherwise fall back to "sudo docker"
if docker info >/dev/null 2>&1; then
    DC="docker compose"
else
    DC="sudo docker compose"
fi

echo "==> Building image with current config..."
$DC build

echo "==> Validating nginx config..."
if ! $DC run --rm --no-deps nginx nginx -t; then
    echo "FAIL: nginx config is invalid (see errors above)"
    exit 1
fi

echo "==> Starting container..."
$DC up -d

echo "==> Response headers:"
curl -sSI "http://localhost:${PORT}/" | sed 's/^/    /'

echo "==> Header checks:"
if curl -sSI "http://localhost:${PORT}/" | grep -qi '^server:'; then
    echo "    FAIL: Server header is still present"
    exit 1
fi
echo "    OK: Server header is absent"
curl -sSI "http://localhost:${PORT}/headers" | grep -qi '^x-lab-test:' \
    && echo "    OK: custom headers still work (X-Lab-Test)"
