from django.apps import AppConfig


class RealtimeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.realtime"
    verbose_name = "Realtime (live dashboard events)"

    def ready(self):
        from django.db.models.signals import post_save

        from apps.integrations.services import register_domain_event_subscriber
        from apps.realtime.bridge import forward_domain_event, on_inspection_saved
        from apps.works.models import Inspection

        register_domain_event_subscriber(forward_domain_event)
        post_save.connect(on_inspection_saved, sender=Inspection,
                          dispatch_uid="realtime.inspection_saved")
