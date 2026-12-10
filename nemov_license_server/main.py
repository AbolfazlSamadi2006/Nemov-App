"""Uvicorn ASGI entry point for Runflare / standalone hosting."""

from app.main import create_app

app = create_app()
