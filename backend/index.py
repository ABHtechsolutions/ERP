"""Vercel entrypoint. The API is built by the create_app() factory, so expose it as `app`.

Needs PORTAL_DATABASE_URL and PORTAL_JWT_SECRET in the Vercel project environment.
"""
from app.main import create_app

app = create_app()
