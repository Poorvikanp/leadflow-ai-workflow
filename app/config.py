"""Settings come from environment variables only. No secrets in code."""
import os
from dotenv import load_dotenv
from dataclasses import dataclass


@dataclass
class Settings:
    db_path: str = "leadflow.db"
    webhook_secret: str = ""
    llm_provider: str = "mock"          # mock | gemini | groq
    llm_model: str = "gemini-2.0-flash"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    prompt_version: str = "v1"
    max_auto_messages: int = 3          # hard cap of automated messages per lead
    conf_review: float = 0.55           # below this -> human review
    cold_park_min: float = 0.75         # Cold below this -> human review (protects Hot recall)
    meet_link: str = "https://meet.google.com/your-booking-link"
    llm_retries: int = 2
    llm_timeout: int = 20
    retry_backoff: float = 0.5

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        e = os.getenv
        return cls(
            db_path=e("DB_PATH", cls.db_path),
            webhook_secret=e("WEBHOOK_SECRET", ""),
            llm_provider=e("LLM_PROVIDER", cls.llm_provider),
            llm_model=e("LLM_MODEL", cls.llm_model),
            gemini_api_key=e("GEMINI_API_KEY", ""),
            groq_api_key=e("GROQ_API_KEY", ""),
            prompt_version=e("PROMPT_VERSION", cls.prompt_version),
            max_auto_messages=int(e("MAX_AUTO_MESSAGES", cls.max_auto_messages)),
            conf_review=float(e("CONF_REVIEW", cls.conf_review)),
            cold_park_min=float(e("COLD_PARK_MIN", cls.cold_park_min)),
            meet_link=e("MEET_LINK", cls.meet_link),
            llm_retries=int(e("LLM_RETRIES", cls.llm_retries)),
            llm_timeout=int(e("LLM_TIMEOUT", cls.llm_timeout)),
            retry_backoff=float(e("RETRY_BACKOFF", cls.retry_backoff)),
        )
