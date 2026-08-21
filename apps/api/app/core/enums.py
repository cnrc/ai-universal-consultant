from enum import StrEnum


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


def to_processing_status(celery_state: str) -> ProcessingStatus:
    return CELERY_STATE_TO_PROCESSING_STATUS.get(celery_state, ProcessingStatus.PENDING)


PROCESSING_STATUS_VALUES = tuple(ProcessingStatus.__members__.values())

CELERY_STATE_TO_PROCESSING_STATUS: dict[str, "ProcessingStatus"] = {
    "PENDING": ProcessingStatus.PENDING,
    "RECEIVED": ProcessingStatus.PENDING,
    "STARTED": ProcessingStatus.PROCESSING,
    "PROGRESS": ProcessingStatus.PROCESSING,
    "RETRY": ProcessingStatus.PENDING,
    "SUCCESS": ProcessingStatus.COMPLETED,
    "FAILURE": ProcessingStatus.FAILED,
    "REVOKED": ProcessingStatus.FAILED,
}
