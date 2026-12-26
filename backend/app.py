"""FastAPI entrypoint for a separate Vercel backend project."""
import os

# Vercel Functions have ephemeral local files. Refuse a deployment that could
# silently collect survey responses into an unusable local SQLite file.
if os.environ.get("VERCEL") == "1" and not (os.environ.get("EXPERIMENT_DATABASE_URL", "").strip() or
        (os.environ.get("GITHUB_STORAGE_REPO", "").strip() and os.environ.get("GITHUB_STORAGE_TOKEN", "").strip())):
    raise RuntimeError("Configure durable study storage before running on Vercel.")

from api import app
