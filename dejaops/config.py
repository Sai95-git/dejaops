"""Settings come from environment variables (a .env file locally). Nothing is hard-coded."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


class ConfigError(RuntimeError):
    """A required setting is missing. The message says how to fix it."""


@dataclass(frozen=True)
class Settings:
    groq_api_key: str
    groq_model: str
    hindsight_api_key: str
    hindsight_base_url: str
    bank_id: str


def load_settings() -> Settings:
    missing = [n for n in ("GROQ_API_KEY", "HINDSIGHT_API_KEY") if not os.getenv(n, "").strip()]
    if missing:
        raise ConfigError(f"Missing {', '.join(missing)}. Copy .env.example to .env and fill in your keys.")
    return Settings(
        groq_api_key=os.environ["GROQ_API_KEY"].strip(),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip(),
        hindsight_api_key=os.environ["HINDSIGHT_API_KEY"].strip(),
        hindsight_base_url=os.getenv("HINDSIGHT_BASE_URL", "https://api.hindsight.ai").strip(),
        bank_id=os.getenv("HINDSIGHT_BANK_ID", "paynest-ops").strip(),
    )
