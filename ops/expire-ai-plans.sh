#!/usr/bin/env bash
# Existing deployment host: schedule every five minutes before enabling the pilot.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose exec -T web python manage.py expire_ai_plans
