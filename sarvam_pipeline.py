from pathlib import Path

from dotenv import dotenv_values
from sarvamai import SarvamAI


PROJECT_DIR = Path(__file__).resolve().parent
ENV_PATH = PROJECT_DIR / ".env"


def create_sarvam_client() -> SarvamAI:
    api_key = dotenv_values(ENV_PATH).get("SARVAM_API_KEY")
    if not api_key:
        raise RuntimeError("SARVAM_API_KEY is missing from .env.")
    return SarvamAI(api_subscription_key=api_key)
