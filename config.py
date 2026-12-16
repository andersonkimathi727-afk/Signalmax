
import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in ("1", "true", "yes", "on")


def env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


class Config:
    # Application
    APP_NAME = "SIGNALMAX"
    SECRET_KEY = os.getenv(
        "SECRET_KEY",
        "development-only-change-this-secret-key"
    )

    # Database
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "sqlite:///signalmax.db"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
    }

    # Security
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = env_bool(
        "SESSION_COOKIE_SECURE",
        False
    )

    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = env_bool(
        "REMEMBER_COOKIE_SECURE",
        False
    )
    REMEMBER_COOKIE_SAMESITE = "Lax"

    # Rate limiting
    RATELIMIT_ENABLED = env_bool("RATELIMIT_ENABLED", True)
    RATELIMIT_STORAGE_URI = os.getenv(
        "RATELIMIT_STORAGE_URI",
        "memory://"
    )
    RATELIMIT_DEFAULT = "200 per day;50 per hour"

    # Business settings
    BUSINESS_NAME = os.getenv("BUSINESS_NAME", "")
    BUSINESS_PHONE = os.getenv("BUSINESS_PHONE", "")
    BUSINESS_EMAIL = os.getenv("BUSINESS_EMAIL", "")
    BUSINESS_ADDRESS = os.getenv("BUSINESS_ADDRESS", "")
    BUSINESS_CURRENCY = os.getenv("BUSINESS_CURRENCY", "KES")
    BUSINESS_TIMEZONE = os.getenv(
        "BUSINESS_TIMEZONE",
        "Africa/Nairobi"
    )

    # MikroTik RouterOS REST API
    MIKROTIK_ENABLED = env_bool("MIKROTIK_ENABLED", False)
    MIKROTIK_HOST = os.getenv("MIKROTIK_HOST", "")
    MIKROTIK_USERNAME = os.getenv("MIKROTIK_USERNAME", "")
    MIKROTIK_PASSWORD = os.getenv("MIKROTIK_PASSWORD", "")
    MIKROTIK_VERIFY_TLS = env_bool(
        "MIKROTIK_VERIFY_TLS",
        True
    )
    MIKROTIK_API_TIMEOUT = env_int(
        "MIKROTIK_API_TIMEOUT",
        10
    )

    # MikroTik access configuration
    MIKROTIK_ACCESS_TYPE = os.getenv(
        "MIKROTIK_ACCESS_TYPE",
        "pppoe"
    ).lower()

    # Safaricom Daraja API
    MPESA_ENABLED = env_bool("MPESA_ENABLED", False)

    MPESA_ENVIRONMENT = os.getenv(
        "MPESA_ENVIRONMENT",
        "sandbox"
    ).lower()

    MPESA_CONSUMER_KEY = os.getenv(
        "MPESA_CONSUMER_KEY",
        ""
    )
    MPESA_CONSUMER_SECRET = os.getenv(
        "MPESA_CONSUMER_SECRET",
        ""
    )
    MPESA_SHORTCODE = os.getenv("MPESA_SHORTCODE", "")
    MPESA_PASSKEY = os.getenv("MPESA_PASSKEY", "")
    MPESA_CALLBACK_URL = os.getenv(
        "MPESA_CALLBACK_URL",
        ""
    )
    MPESA_CALLBACK_TOKEN = os.getenv(
        "MPESA_CALLBACK_TOKEN",
        ""
    )

    MPESA_TRANSACTION_TYPE = os.getenv(
        "MPESA_TRANSACTION_TYPE",
        "CustomerPayBillOnline"
    )

    # Uploads
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    UPLOAD_FOLDER = str(BASE_DIR / "uploads")

    # Pagination
    ITEMS_PER_PAGE = env_int("ITEMS_PER_PAGE", 20)


class DevelopmentConfig(Config):
    DEBUG = True
    TESTING = False


class TestingConfig(Config):
    DEBUG = False
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "TEST_DATABASE_URL",
        "sqlite://"
    )


class ProductionConfig(Config):
    DEBUG = False
    TESTING = False

    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True

    @classmethod
    def validate(cls):
        errors = []

        if not cls.SECRET_KEY or cls.SECRET_KEY == (
            "development-only-change-this-secret-key"
        ):
            errors.append("Set a strong SECRET_KEY.")

        if cls.MIKROTIK_ENABLED:
            if not cls.MIKROTIK_HOST:
                errors.append("MIKROTIK_HOST is required.")
            if not cls.MIKROTIK_USERNAME:
                errors.append("MIKROTIK_USERNAME is required.")
            if not cls.MIKROTIK_PASSWORD:
                errors.append("MIKROTIK_PASSWORD is required.")

        if cls.MPESA_ENABLED:
            required = {
                "MPESA_CONSUMER_KEY": cls.MPESA_CONSUMER_KEY,
                "MPESA_CONSUMER_SECRET": cls.MPESA_CONSUMER_SECRET,
                "MPESA_SHORTCODE": cls.MPESA_SHORTCODE,
                "MPESA_PASSKEY": cls.MPESA_PASSKEY,
                "MPESA_CALLBACK_URL": cls.MPESA_CALLBACK_URL,
                "MPESA_CALLBACK_TOKEN": cls.MPESA_CALLBACK_TOKEN,
            }

            for key, value in required.items():
                if not value:
                    errors.append(f"{key} is required.")

        if errors:
            raise RuntimeError(
                "Production configuration errors: "
                + " ".join(errors)
            )


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
