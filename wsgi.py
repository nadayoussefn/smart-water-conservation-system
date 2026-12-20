"""Production entry point (gunicorn wsgi:app).
On start it creates missing tables and adds missing columns (additive only, see app/migrations.py)."""
from app import create_app
from app.migrations import upgrade

app = create_app()
with app.app_context():
    upgrade()
