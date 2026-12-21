from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    jwt_secret: str
    otp_provider_api_key: str
    use_real_otp: bool = False
    environment: str = "dev"
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    otp_resend_cooldown_seconds: int = 60
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    reauth_ttl_seconds: int = 300
    step_up_required: bool = True
    member_invite_ttl_days: int = 7

    class Config:
        env_file = ".env"


settings = Settings()