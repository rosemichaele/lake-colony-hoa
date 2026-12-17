from django.apps import AppConfig


class CommunityConfig(AppConfig):
    name = "community"

    def ready(self):
        """Connect the app's signal handlers."""
        from . import signals  # noqa: F401
