from functools import lru_cache
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_name: str = "Outreach Desk"
    app_env: str = "development"
    secret_key: SecretStr = SecretStr("development-only-change-this-secret")
    encryption_key: str = ""
    database_url: str = "sqlite:///./outreach_desk.db"
    base_url: str = "http://127.0.0.1:5001"
    session_https_only: bool = False
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://127.0.0.1:5001/auth/google/callback"
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant: str = "common"
    microsoft_redirect_uri: str = "http://127.0.0.1:5001/auth/microsoft/callback"
    daily_send_limit: int = 20
    send_mode: str = "dry_run"
    run_scheduler: bool = True

@lru_cache
def get_settings():
    return Settings()

settings = get_settings()
