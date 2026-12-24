"""All settings come from environment variables (see .env.example). No secrets in code."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes"}


DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{ROOT / 'twiggy.db'}"
# Neon gives "postgresql://..."; SQLAlchemy needs the psycopg 3 driver name.
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len("postgresql://"):]

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data" / "raw" / "twiggy_genie_v1"))

SIM_SPEED = float(os.getenv("SIM_SPEED", "1"))
ENFORCE_OPEN_HOURS = _bool("ENFORCE_OPEN_HOURS", False)

# Business rules (documented in ARCHITECTURE.md)
HIGH_VALUE_LIMIT = 2000          # rupees: orders above this need a second confirmation (M5)
CONFIRMATION_TTL_MINUTES = 10    # preview_order confirmation id lifetime (M3)
MAX_QTY_PER_LINE = 50
ROAD_FACTOR = 1.3                # straight-line km -> road km
RIDER_SPEED_KMPH = 25            # fixed travel speed for ETA (M2)
TOKEN_DAYS = 60                  # login/eval tokens stay valid past 31 Jan

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite")  # used if the first is busy
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()  # optional backup provider, used when Gemini fails or is silent
GROQ_MODELS = [m.strip() for m in os.getenv("GROQ_MODELS", "openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b").split(",") if m.strip()]
CHAT_PER_MINUTE = int(os.getenv("CHAT_PER_MINUTE", "12"))    # messages per user
CHAT_PER_MINUTE_IP = int(os.getenv("CHAT_PER_MINUTE_IP", "30"))  # messages per network address
CHAT_DAILY_LIMIT = int(os.getenv("CHAT_DAILY_LIMIT", "1000"))  # messages from everyone, protects the LLM quota
