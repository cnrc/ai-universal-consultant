import logging
from celery import shared_task

logger = logging.getLogger(__name__)

@shared_task(
    bind=True, 
    name="tasks.health_check",
    max_retries=3, 
    default_retry_delay=60
)
def health_check(self):
    try:
        logger.info("Celery worker is alive!")
        return "pong"
    except Exception as exc:
        raise self.retry(exc=exc)
