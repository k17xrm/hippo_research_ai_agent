"""Environment-backed application settings."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True, slots=True)
class Settings:
    llm_provider: str = "ollama"
    llm_model: str = "qwen3:8b"
    llm_timeout: float = 60.0
    ollama_host: str = "http://127.0.0.1:11434"
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    search_candidate_limit: int = 30

    @property
    def llm_host(self) -> str:
        """Endpoint recorded in call logs for the configured provider."""
        return "https://api.anthropic.com" if self.llm_provider == "anthropic" else self.ollama_host

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        return cls(
            llm_provider=os.getenv("LLM_PROVIDER", "ollama").lower(),
            llm_model=os.getenv("LLM_MODEL", "qwen3:8b"),
            llm_timeout=float(os.getenv("LLM_TIMEOUT", "60")),
            ollama_host=os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434"),
            openai_api_key=os.getenv("OPENAI_API_KEY") or None,
            # None lets the Anthropic SDK fall back to ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile.
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
            search_candidate_limit=int(os.getenv("SEARCH_CANDIDATE_LIMIT", "30")),
        )
