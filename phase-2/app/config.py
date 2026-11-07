from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./ledgerforge.db"
    data_dir: str = "./data"
    secret_key: str = "dev-only-change-me"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
