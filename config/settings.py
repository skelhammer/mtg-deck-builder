"""Django settings for the MTG deck builder.

Everything machine- or person-specific comes from environment variables, loaded
from a local ``.env`` file that is never committed. See ``.env.example``.
"""

import os
import socket
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(name, default=None, *, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        raise ImproperlyConfigured(f"Set {name} in .env (see .env.example).")
    return value


def env_bool(name, default=False):
    return str(env(name, "1" if default else "0")).strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("DJANGO_SECRET_KEY", required=True)
DEBUG = env_bool("DJANGO_DEBUG")



def lan_addresses():
    """This computer's own network names and IPv4 addresses, found at startup."""
    found = set()
    try:
        name = socket.gethostname()
        found.update({name, name.lower(), f"{name.lower()}.local"})
        for info in socket.getaddrinfo(name, None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    return sorted(found)


# The app runs on a laptop and is opened from a phone on the same home network,
# so the laptop's own addresses are allowed automatically. Anything else (e.g. a
# hostname you set up yourself) can be added in .env.
ALLOWED_HOSTS = (
    ["localhost", "127.0.0.1", "[::1]"]
    + lan_addresses()
    + [h.strip() for h in env("DJANGO_ALLOWED_HOSTS", "").split(",") if h.strip()]
)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "accounts",
    "cards",
    "collection",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "cards.context_processors.last_sync",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DATABASE_NAME", "mtg_deck_builder"),
        "USER": env("DATABASE_USER", "mtg"),
        "PASSWORD": env("DATABASE_PASSWORD", ""),
        "HOST": env("DATABASE_HOST", "localhost"),
        "PORT": env("DATABASE_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }
}

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
# WhiteNoise serves static files when DEBUG is off (e.g. `manage.py serve`), straight
# from the app folders so no collectstatic step is needed.
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = DEBUG

# Uploaded CSVs are read in memory; ManaBox exports of big collections stay well under this.
DATA_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024

# Downloaded bulk files and cached card images live here (gitignored).
DATA_DIR = Path(env("MTG_DATA_DIR", str(BASE_DIR / "data")))

# Scryfall asks every client to identify itself. Keep this generic: app name,
# version and the public repository, never a personal email address.
SCRYFALL_USER_AGENT = env(
    "SCRYFALL_USER_AGENT",
    "mtg-deck-builder/0.1 (+https://github.com/skelhammer/mtg-deck-builder)",
)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "cards": {"handlers": ["console"], "level": "INFO"},
    },
}

# Commander brackets (https://magic.wizards.com/en/content/commander-format). Settings, not
# code, so they can follow rule changes: the most Game Changers a bracket allows (None = any),
# and the highest bracket that still bans mass land denial and chained extra turns.
COMMANDER_BRACKET_GAME_CHANGERS = {1: 0, 2: 0, 3: 3, 4: None, 5: None}
COMMANDER_BRACKET_NO_MASS_LAND_DENIAL = 3
COMMANDER_BRACKET_NO_CHAINED_EXTRA_TURNS = 3

# What a 100-card deck usually wants of each job: (low, high). Counted from Scryfall's
# oracle tags; the deck page shows each count against these.
COMMANDER_DECK_TARGETS = {
    "lands": (36, 38),
    "ramp": (10, 12),
    "draw": (10, 12),
    "removal": (8, 12),
    "wipes": (2, 4),
    "protection": (3, 6),
    # Answers to a permanent already on the battlefield.
    "answers-artifact": (3, 99),
    "answers-enchantment": (3, 99),
    "answers-planeswalker": (3, 99),
}

# AI helper ("Ask"): runs the Claude Code command-line tool installed on this computer, signed in with
# your own Claude account, so there's no API key and nothing extra to pay. Its built-in tools are turned
# off: it only reads the deck and collection text the app hands it.
AI_COMMAND = env("AI_COMMAND", "claude")
AI_MODEL = env("AI_MODEL", "")  # empty: the command's own default model
AI_TIMEOUT = int(env("AI_TIMEOUT", "300"))  # seconds
