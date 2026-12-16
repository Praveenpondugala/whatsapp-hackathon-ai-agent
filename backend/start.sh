#!/bin/sh
set -e

echo "Running database migrations..."
alembic upgrade head

# One worker by default: uploads are indexed in-process and login rate limits are per process.
# X-Forwarded-For is only believed from proxies on private networks (the nginx container, Docker's gateway
# for a host-side tunnel such as ngrok). With "*", anyone could send a fake client IP and get a fresh
# login-attempt allowance on every try. Set FORWARDED_ALLOW_IPS to your proxy's address range if it differs.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-1}" \
    --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16}"
