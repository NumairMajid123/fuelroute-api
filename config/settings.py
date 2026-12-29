"""Django settings for the FuelRoute API.

The service is stateless: fuel stations are loaded into memory from a
pre-geocoded CSV, so no database is required.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = _env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if h]

INSTALLED_APPS = [
    "rest_framework",
    "drf_spectacular",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

# Let map tile servers (OpenStreetMap) see where requests come from, as their usage policy requires.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# No database: the API is stateless.
DATABASES = {}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "fuelroute",
    }
}

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "routing.views.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "FuelRoute API",
    "DESCRIPTION": (
        "Give a start and finish inside the USA and get the driving route, the cost-optimal fuel stops "
        "(500-mile range), the total fuel cost at 10 MPG and a GeoJSON map."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# --------------------------------------------------------------------------
# FuelRoute configuration
# --------------------------------------------------------------------------
FUELROUTE = {
    # Vehicle (fixed by the assignment).
    "VEHICLE_RANGE_MILES": 500.0,
    "VEHICLE_MPG": 10.0,
    # Only stations whose position is within this many miles of the route
    # are considered. Can be overridden per request with `corridor_miles`.
    "DEFAULT_CORRIDOR_MILES": 10.0,
    "MAX_CORRIDOR_MILES": 25.0,
    # Tie-breaker so we never add a stop to save a fraction of a cent.
    "STOP_PENALTY_USD": 0.01,
    # Free routing API: OSRM (no API key). Point at your own instance for production.
    "OSRM_BASE_URL": os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org"),
    # Free geocoder, only used when a location is not "lat,lng", a ZIP or "City, ST".
    "NOMINATIM_URL": os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search"),
    "HTTP_USER_AGENT": os.environ.get("FUELROUTE_USER_AGENT", "fuelroute-api/1.0 (coding assessment)"),
    "HTTP_TIMEOUT_SECONDS": 20,
    "CACHE_TTL_SECONDS": 3600,
    # Base map tiles for the HTML map page. No API key needed: Esri World Street Map (free with
    # attribution). OpenStreetMap's own tile servers block localhost/demo traffic and CARTO now needs a
    # key. Override with MAP_TILE_URL (Leaflet {z}/{x}/{y} template) if you have another provider.
    "MAP_TILE_URL": os.environ.get(
        "MAP_TILE_URL",
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"),
    "MAP_TILE_ATTRIBUTION": os.environ.get(
        "MAP_TILE_ATTRIBUTION", "Tiles &copy; Esri &mdash; Source: Esri, DeLorme, NAVTEQ, USGS, and others"),
    "STATIONS_CSV": BASE_DIR / "routing" / "data" / "stations_geocoded.csv",
}
