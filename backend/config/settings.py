from config.env import get_env

env = get_env()

SECRET_KEY = env.django_secret_key
DEBUG = env.django_debug
ALLOWED_HOSTS = [h.strip() for h in env.django_allowed_hosts.split(",") if h.strip()]

DATABASES: dict = {}  # aucune base SQL : MongoDB est accédé via PyMongo

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",  # hashers et imports DRF uniquement, aucune table utilisée
    "rest_framework",
    "core",
    "apps.accounts",
    "apps.projects",
    "apps.documents",
    "apps.analysis",
    "apps.suggestions",
    "apps.assistant",
    "apps.generation",
    "apps.exports",
    "apps.integrations",
]

MIDDLEWARE = [
    "core.middleware.RequestIdMiddleware",
    "core.middleware.SecurityHeadersMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
APPEND_SLASH = False
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "fr"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

DATA_UPLOAD_MAX_MEMORY_SIZE = (env.max_upload_mb + 1) * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = (env.max_upload_mb + 1) * 1024 * 1024  # jamais écrit sur disque (RM-12)

_rates = {"user": "300/min", "anon": "30/min", "ai": "20/min", "auth": "10/min", "integration": "60/min"}
if env.app_env == "test":
    _rates = {k: "10000/min" for k in _rates}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["core.auth.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["core.auth.IsAuthenticatedMongoUser"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser", "rest_framework.parsers.MultiPartParser"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "core.errors.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": ["core.throttling.UserRateThrottle", "core.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": _rates,
    "URL_FORMAT_OVERRIDE": None,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "core.logging.JsonFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": env.log_level},
    "loggers": {"httpx": {"level": "WARNING"}, "pymongo": {"level": "WARNING"}},
}
