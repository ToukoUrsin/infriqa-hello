import os, subprocess
VERSION = os.environ.get("APP_VERSION") or "dev"
CATALOG = os.environ.get("CATALOG_PATH", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "catalog.sqlite"))
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://hk-llm-relay.fly.dev/v1").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-6-luna")
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "20"))
LLM_DISABLED = os.environ.get("LLM_DISABLED", "") == "1"     # chaos switch: forces the deterministic path
DATABASE_URL = os.environ.get("DATABASE_URL", "")             # Postgres (Infriqa) when set, else SQLite
TELEMETRY_SQLITE = os.environ.get("TELEMETRY_SQLITE", "/tmp/samesalt-telemetry.sqlite")
# gpt-6-luna list prices, USD per token (relay README, checked 2026-12-01)
PRICE_IN, PRICE_CACHED, PRICE_WRITE, PRICE_OUT = 0.10e-6, 0.01e-6, 0.125e-6, 0.50e-6
RATE_PER_MIN = int(os.environ.get("RATE_PER_MIN", "30"))
OPS_KEY = os.environ.get("OPS_KEY", "")   # replays, drills and the canary tag their traffic only with this key; anything else counts as web
MAX_LINES = 15
MAX_IMAGE_BYTES = 4_000_000
