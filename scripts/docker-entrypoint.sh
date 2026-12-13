#!/bin/sh
set -eu

# Миграции выполняются один раз при старте контейнера API.
alembic upgrade head
exec uvicorn lab4.server:app --factory --host 0.0.0.0 --port "${PORT:-8000}"
