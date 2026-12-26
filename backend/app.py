"""FastAPI entrypoint for a separate Vercel backend project."""
import os

# Vercel Functions have ephemeral local files. Refuse a deployment that could
# silently collect survey responses into an unusable local SQLite file.
if os.environ.get("VERCEL") == "1" and not os.environ.get("EXPERIMENT_DATABASE_URL", "").strip():
    raise RuntimeError("Configure EXPERIMENT_DATABASE_URL before running the study on Vercel.")

from api import app
