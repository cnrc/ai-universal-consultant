from enum import StrEnum


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


PROCESSING_STATUS_VALUES = tuple(ProcessingStatus.__members__.values())

CELERY_STATE_TO_PROCESSING_STATUS: dict[str, "ProcessingStatus"] = {
    "PENDING": ProcessingStatus.PENDING,
    "RECIVED": ProcessingStatus.PENDING,
    "STARTED": ProcessingStatus.PROCESSING,
    "PROGRESS": ProcessingStatus.PROCESSING,
    "RETRY": ProcessingStatus.PENDING,
    "SUCCESS": ProcessingStatus.COMPLETED,
    "FAILURE": ProcessingStatus.FAILED,
    "REVOKED": ProcessingStatus.FAILED,
}
