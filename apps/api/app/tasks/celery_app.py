from celery import Celery
from app.core.config import settings

app = Celery("app_worker")

app.config_from_object(settings.celery_config)
