import os
import secrets
from datetime import timedelta


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


_WEAK_SECRETS = {"", "dev-secret", "jujubacomarroz", "change-me", "secret"}


def _resolve_secret_key() -> str:
    env_secret = (os.getenv("SECRET_KEY") or "").strip()
    if env_secret and env_secret not in _WEAK_SECRETS and len(env_secret) >= 24:
        return env_secret
    # Gera chave forte efêmera quando não há segredo seguro configurado
    return secrets.token_hex(32)


class Config:
    ENV = os.getenv("FLASK_ENV", "development").strip().lower()
    IS_PRODUCTION = ENV == "production"
    DEBUG = _env_bool("FLASK_DEBUG", default=False)

    SECRET_KEY = _resolve_secret_key()
    USING_EPHEMERAL_SECRET = (os.getenv("SECRET_KEY") or "").strip() in _WEAK_SECRETS or len(
        (os.getenv("SECRET_KEY") or "").strip()
    ) < 24

    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///consultas.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    # Cookies e Sessão
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", default=IS_PRODUCTION)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", default=IS_PRODUCTION)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # CSRF
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Rate Limiting
    RATELIMIT_ENABLED = _env_bool("RATELIMIT_ENABLED", default=True)
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True

    # Dados da Clínica
    CLINIC_NAME = os.getenv("CLINIC_NAME", "OdontoCare Clínica Odontológica")
    CLINIC_PHONE = os.getenv("CLINIC_PHONE", "(61) 3333-4444")
    CLINIC_WHATSAPP = os.getenv("CLINIC_WHATSAPP", "+5561999999999")
    CLINIC_ADDRESS = os.getenv("CLINIC_ADDRESS", "SCS Quadra 2, Bloco C - Sala 402, Brasília - DF")
    CLINIC_EMAIL = os.getenv("CLINIC_EMAIL", "contato@odontocare.com.br")

    # Credenciais iniciais de administração e API
    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip() or "admin"
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()
    API_ADMIN_TOKEN = os.getenv("API_ADMIN_TOKEN", "").strip()

    # Regras de agenda e expediente
    SLOT_MINUTES = int(os.getenv("SLOT_MINUTES", "30"))
    WORK_START_HOUR = int(os.getenv("WORK_START_HOUR", "8"))
    WORK_END_HOUR = int(os.getenv("WORK_END_HOUR", "18"))
    LUNCH_START_HOUR = int(os.getenv("LUNCH_START_HOUR", "12"))
    LUNCH_END_HOUR = int(os.getenv("LUNCH_END_HOUR", "13"))
    SATURDAY_END_HOUR = int(os.getenv("SATURDAY_END_HOUR", "13"))
    MIN_CANCEL_HOURS = int(os.getenv("MIN_CANCEL_HOURS", "2"))

    # E-mail (SMTP)
    MAIL_SERVER = os.getenv("MAIL_SERVER", "localhost")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USE_TLS = _env_bool("MAIL_USE_TLS", default=True)
    MAIL_USE_SSL = _env_bool("MAIL_USE_SSL", default=False)
    MAIL_USERNAME = os.getenv("MAIL_USERNAME") or None
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD") or None
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER") or MAIL_USERNAME
    MAIL_SUPPRESS_SEND = _env_bool(
        "MAIL_SUPPRESS_SEND",
        default=not bool(os.getenv("MAIL_USERNAME") and os.getenv("MAIL_PASSWORD")),
    )

    # Twilio WhatsApp
    TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID") or None
    TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN") or None
    TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM") or None


class TestingConfig(Config):
    TESTING = True
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = True
    RATELIMIT_ENABLED = False
    MAIL_SUPPRESS_SEND = True
    SECRET_KEY = "test-secret-key-with-sufficient-length-for-pytest-suite"
    SESSION_COOKIE_SECURE = False
    API_ADMIN_TOKEN = "test-admin-api-token-123456"
