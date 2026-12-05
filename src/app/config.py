import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./yubi.db")
HMAC_SECRET = os.getenv("HMAC_SECRET", "development-only-placeholder-key-change-me")
STATIC_DIR = os.getenv("STATIC_DIR", "frontend")
