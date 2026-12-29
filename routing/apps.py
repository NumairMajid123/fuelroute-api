from django.apps import AppConfig


class RoutingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "routing"

    def ready(self):
        # Warm the in-memory lookups once at startup so the first request is as fast as the rest.
        from .services.geocoding import city_index
        from .services.stations import get_index

        city_index()
        get_index()
