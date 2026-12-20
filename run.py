"""Start the development server:  python run.py
For the ESP32 to reach it on your Wi-Fi, it listens on all interfaces (0.0.0.0)."""
import os

from app import create_app
from app.migrations import upgrade

app = create_app()

if __name__ == "__main__":
    with app.app_context():
        # Creates missing tables and adds missing columns (additive only, see app/migrations.py).
        upgrade()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)),
            debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
