"""Runtime configuration, read from environment variables prefixed with ``AMY_``."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AMY_", env_file=".env", extra="ignore")

    data_dir: Path = Path("/data")

    api_key: str | None = None
    hub_secret: str | None = None
    directory_allow_hosts: str = ""

    static_dir: Path = Path("/app/static")

    def allow_hosts(self) -> set[str]:
        """Hosts inside the network that a person's Immich address may point at."""
        return {
            h.strip().lower().rstrip(".")
            for h in self.directory_allow_hosts.split(",")
            if h.strip()
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
