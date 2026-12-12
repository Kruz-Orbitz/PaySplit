from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "PaySplit"
    APP_ENV: str = "development"
    DEBUG: bool = True
    CORS_ORIGINS: str = ""

    DATABASE_URL: str = ""

    SUPABASE_URL: str = ""
    SUPABASE_KEY: str = ""

    DOJAH_APP_ID: str = ""
    DOJAH_SECRET_KEY: str = ""
    DOJAH_WEBHOOK_SECRET: str = ""
    DOJAH_WIDGET_ID: str = ""
    DOJAH_BASE_URL: str = "https://sandbox.dojah.io"

    NINJA_API_KEY: str = ""
    NINJA_FLOW_ID: str = ""
    NINJA_WEBHOOK_SECRET: str = ""
    NINJA_BASE_URL: str = "https://api.sandbox.ninja.boucloud.io"

    HEPAID_SECRET_KEY: str = ""
    HEPAID_BASE_URL: str = "https://hepaid-be-dev-14573850302.europe-west1.run.app/v1"
    HEPAID_CALLBACK_URL: str = ""
    HEPAID_WEBHOOK_SECRET: str = ""

    PAYSTACK_SECRET_KEY: str = ""
    PAYSTACK_WEBHOOK_SECRET: str = ""
    PAYSTACK_BASE_URL: str = "https://api.paystack.co"
    PAYSTACK_MODE: str = "test"

    SMTP_HOST: str = "smtp.zeptomail.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = "emailapikey"
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""

    SECRET_KEY: str = ""
    DATA_ENCRYPTION_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )


settings = Settings()
