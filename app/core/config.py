from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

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
    cors_origins: str = ""
    rate_limit_enabled: bool = True
    audit_anchor_dir: str = "audit_anchors"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _safe_outside_dev(self):
        if self.environment not in ("dev", "test"):
            if len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be at least 32 characters outside dev and test")
            if not self.step_up_required:
                raise ValueError("STEP_UP_REQUIRED cannot be disabled outside dev and test")
            if not self.cors_origin_list:
                raise ValueError("CORS_ORIGINS must list your app's origins outside dev and test")
        return self


settings = Settings()