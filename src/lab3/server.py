"""Точка входа ASGI: uvicorn lab3.server:app --factory."""

from __future__ import annotations

from fastapi import FastAPI

from lab3.app import build_app


def app() -> FastAPI:
    return build_app(recover_on_startup=True).http_app
