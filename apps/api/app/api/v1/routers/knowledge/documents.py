import mimetypes
from datetime import datetime
from typing import List, Optional
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from app.api.dependencies import (
    get_knowledge_service,
    get_effective_customer_id,
    require_capability,
)
from app.core.enums import DocumentErrorCode, DocumentStatus
from app.core.capabilities import Capability
from app.core.error_messages import public_error_message
from app.services.knowledge import pipeline
from app.services.knowledge.documents import (
    CONTENT_PREVIEW_DEFAULT_CHARS,
    CONTENT_PREVIEW_MAX_CHARS,
    KnowledgeService,
)

router = APIRouter(prefix="/knowledge/documents", tags=["Knowledge Base"])


class KnowledgeDocumentResponse(BaseModel):
    """Схема ответа, возвращающая метаданные документа пользователю."""

    id: UUID = Field(...)
    customer_id: UUID = Field(...)
    file_name: str = Field(...)
    file_path: str = Field(...)
    source_url: Optional[str] = Field(default=None)

    status: DocumentStatus = Field(...)
    progress: int = Field(..., ge=0, le=100)

    chunk_count: int = Field(default=0)
    embedded_chunk_count: int = Field(default=0)

    created_at: datetime = Field(...)
    updated_at: datetime = Field(...)
    started_at: Optional[datetime] = Field(default=None)
    finished_at: Optional[datetime] = Field(default=None)
    parsed_at: Optional[datetime] = Field(default=None)

    error_code: Optional[DocumentErrorCode] = Field(default=None)
    error_message: Optional[str] = Field(default=None)

    # Внутренний путь в хранилище: используется только для вычисления
    # available_actions и в ответ не попадает.
    parsed_artifact_path: Optional[str] = Field(default=None, exclude=True)

    model_config = ConfigDict(from_attributes=True)

    @field_validator("status", mode="after")
    @classmethod
    def validate_status(cls, value: str) -> str:
        """Проверка допустимых статусов жизненного цикла документа."""
        allowed = {status.value for status in DocumentStatus}
        if value not in allowed:
            raise ValueError(f"Invalid document status: {value}")
        return value

    @model_validator(mode="after")
    def _hide_raw_error(self) -> "KnowledgeDocumentResponse":
        """Сырой текст исключения наружу не отдаётся (возможны секреты)."""
        self.error_message = public_error_message(self.error_code, self.error_message)
        return self

    @computed_field
    def is_processed(self) -> bool:
        """Готов ли документ к RAG-поиску."""
        return self.status == DocumentStatus.READY

    @computed_field
    def stage(self) -> pipeline.DocumentStage:
        """Текущий этап для UI (parsed/chunked/embedded -> ближайший следующий)."""
        return pipeline.display_stage(self.status)

    @computed_field
    def failed_stage(self) -> Optional[pipeline.DocumentStage]:
        """Этап, на котором упала обработка; именно его повторяет Retry."""
        return pipeline.failed_stage(self.status, self.error_code)

    @computed_field
    def progress_percent(self) -> int:
        """Процент готовности; на векторизации уточняется по числу чанков."""
        return pipeline.progress_percent(
            self.status, self.progress, self.chunk_count, self.embedded_chunk_count
        )

    @computed_field
    def available_actions(self) -> List[pipeline.DocumentAction]:
        """Действия, допустимые сейчас по серверному статусу."""
        return pipeline.available_actions(
            self.status,
            chunk_count=self.chunk_count,
            error_code=self.error_code,
            content_available=pipeline.has_extracted_content(
                self.status,
                has_artifact=bool(self.parsed_artifact_path),
                has_parsed_at=self.parsed_at is not None,
            ),
        )


class DocumentContentResponse(BaseModel):
    """Извлечённый текст документа (предпросмотр, обрезается по размеру)."""

    text: str
    truncated: bool
    max_chars: int


@router.post(
    "",
    summary="Загрузить документ базы знаний",
    description="Принимает файл от администратора/менеджера, проверяет валидность и передает в сервис.",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    file: UploadFile = File(...),
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_WRITE)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    return await service.upload_document(customer_id=customer_id, file=file)


@router.get(
    "",
    summary="Получить список документов",
    description="Возвращает реестр всех файлов текущего тенанта.",
    response_model=List[KnowledgeDocumentResponse],
    status_code=status.HTTP_200_OK,
)
async def list_documents(
    skip: int = Query(0, ge=0, description="Сколько записей пропустить"),
    limit: Optional[int] = Query(
        None,
        ge=1,
        le=500,
        description="Сколько записей вернуть (без limit — весь список)",
    ),
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_READ)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    return await service.get_documents(
        customer_id=customer_id,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/{id}/download",
    summary="Скачать исходный файл документа",
    description="Возвращает исходный файл из хранилища с проверкой Tenant Isolation.",
    status_code=status.HTTP_200_OK,
)
async def download_document(
    id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_READ)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    data, file_name = await service.get_document_bytes(
        customer_id=customer_id, document_id=id
    )
    content_type = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}"
        },
    )


@router.get(
    "/{id}",
    summary="Получить метаданные документа",
    description="Возвращает информацию о файле с проверкой Tenant Isolation.",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_document(
    id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_READ)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    return await service.get_document_by_id(customer_id=customer_id, document_id=id)


@router.delete(
    "/{id}",
    summary="Удалить документ базы знаний",
    description="Удаляет файл из S3-хранилища и запись из БД.",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_document(
    id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_WRITE)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    await service.delete_document(customer_id=customer_id, document_id=id)


@router.post(
    "/{id}/retry",
    summary="Перезапустить обработку документа",
    description="Сбрасывает статус failed-документа на uploaded и запускает пайплайн заново.",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def retry_document(
    id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_WRITE)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    return await service.retry_document(customer_id=customer_id, document_id=id)


@router.post(
    "/{id}/reparse",
    summary="Повторить парсинг и всю обработку документа",
    description=(
        "Для ready/failed-документа: удаляет чанки и запускает пайплайн "
        "с начала (парсинг -> чанкинг -> векторизация -> индексация)."
    ),
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def reparse_document(
    id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_WRITE)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    return await service.reparse_document(customer_id=customer_id, document_id=id)


@router.post(
    "/{id}/revectorize",
    summary="Пересчитать эмбеддинги документа",
    description=(
        "Для ready/failed-документа с готовыми чанками: обнуляет векторы и "
        "запускает только стадию векторизации (парсинг не повторяется)."
    ),
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def revectorize_document(
    id: UUID,
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_WRITE)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    return await service.revectorize_document(customer_id=customer_id, document_id=id)


@router.get(
    "/{id}/content",
    summary="Извлечённое содержимое документа",
    description="Текст, полученный на стадии парсинга (обрезается по max_chars).",
    response_model=DocumentContentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_document_content(
    id: UUID,
    max_chars: int = Query(
        default=CONTENT_PREVIEW_DEFAULT_CHARS,
        ge=1,
        le=CONTENT_PREVIEW_MAX_CHARS,
    ),
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_READ)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    text, truncated = await service.get_extracted_content(
        customer_id=customer_id, document_id=id, max_chars=max_chars
    )
    return DocumentContentResponse(text=text, truncated=truncated, max_chars=max_chars)
