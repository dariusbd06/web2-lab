"""Production entrypoint: python -m app.serve

Applies database migrations, then serves on all interfaces at $PORT (set by Render).
"""
import os
from pathlib import Path

import uvicorn
from alembic.config import Config

from alembic import command
from app.config import get_settings

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


def main() -> None:
    # A failed migration raises, so the deploy fails instead of serving an old schema
    command.upgrade(Config(str(ALEMBIC_INI)), "head")
    port = int(os.environ.get("PORT") or get_settings().APP_PORT)
    uvicorn.run("app.main:app", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
