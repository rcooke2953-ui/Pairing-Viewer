"""
Cloud / production entry point for 740 Misfits Race Manager.

Used by gunicorn:   gunicorn wsgi:app
Railway starts this via the command in railway.toml.

Environment variables (set in Railway dashboard or .env):
  ADMIN_PASSWORD   – password for the management UI  (required for cloud)
  SECRET_KEY       – random string for session signing (required for cloud)
  RACE_DATABASE    – path to SQLite file, e.g. /data/rc.sqlite
  PUBLIC_URL       – your Railway/Render public URL, e.g. https://xyz.railway.app
                     (used so the /mobile QR page shows the correct URL)
  PORT             – set automatically by Railway / Render (do not override)
"""

import os
from app_desktop import app

# Ensure the database directory exists (Railway persistent volume = /data)
db_path = os.environ.get("RACE_DATABASE", "rc.sqlite")
db_dir  = os.path.dirname(db_path)
if db_dir:
    os.makedirs(db_dir, exist_ok=True)

# Initialize DB tables if this is a fresh volume
with app.app_context():
    from app_desktop import init_db
    init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
