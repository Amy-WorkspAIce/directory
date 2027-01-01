"""Runtime configuration, read from environment variables prefixed with ``AMY_``."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AMY_", env_file=".env", extra="ignore")

    data_dir: Path = Path("/data")

    api_key: str | None = None
    hub_secret: str | None = None
    directory_allow_hosts: str = ""
    immich_url: str | None = None

    static_dir: Path = Path("/app/static")

    def allow_hosts(self) -> set[str]:
        """Hosts inside the network that a person's Immich address may point at: the suite's
        ``AMY_FETCH_ALLOW_HOSTS`` plus the older ``AMY_DIRECTORY_ALLOW_HOSTS``."""
        entries = f"{os.environ.get('AMY_FETCH_ALLOW_HOSTS', '')},{self.directory_allow_hosts}"
        return {h.strip().lower().rstrip(".") for h in entries.split(",") if h.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
