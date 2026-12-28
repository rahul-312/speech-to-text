"""Test settings. Set TEST_DATABASE_URL to run against Postgres; default is SQLite."""

import os

# Set before importing settings so .env can never point tests at a real database.
os.environ["DEBUG"] = "1"
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", "")

from .settings import *  # noqa: E402, F403

ASR_CHECKPOINT = ""
ASR_HINDI_CHECKPOINT = ""
