from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "walkie_talkie",
    broker=settings.CELERY_BROKER_URL,
    include=[
        "app.tasks.indexing",  #execute tasks from here
    ],
)

celery_app.conf.update(
    task_serializer="json",  #accept only json payloads
    accept_content=["json"],  #read only json payloads
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,

    task_track_started=True,
    result_backend="redis://localhost:6380/2",

    worker_prefetch_multiplier=1,  # 1 worker 1 task at a time
    task_acks_late=True,  #ack success only after the job is actual success do not ack right after fetching it from redis
)
celery_app.autodiscover_tasks(
    ["app.tasks"],
    force=True
)
celery_app.conf.imports = ("app.tasks.indexing",)