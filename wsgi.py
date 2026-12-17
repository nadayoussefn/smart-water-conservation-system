"""Production entry point (gunicorn wsgi:app). Creates tables on start if missing."""
from app import create_app
from app.extensions import db

app = create_app()
with app.app_context():
    db.create_all()
