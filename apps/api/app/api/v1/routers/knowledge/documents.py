import mimetypes
from datetime import datetime
from typing import List, Optional
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, computed_field

from app.api.dependencies import (
    get_knowledge_service,
    get_effective_customer_id,
    require_capability,
)
from app.core.enums import DocumentErrorCode, DocumentStatus
from app.core.capabilities import Capability
from app.services.knowledge.documents import KnowledgeService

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

    parsed_artifact_path: Optional[str] = Field(default=None)

    model_config = ConfigDict(from_attributes=True)

    @field_validator("status", mode="after")
    @classmethod
    def validate_status(cls, value: str) -> str:
        """Проверка допустимых статусов жизненного цикла документа."""
        allowed = {status.value for status in DocumentStatus}
        if value not in allowed:
            raise ValueError(f"Invalid document status: {value}")
        return value

    @computed_field
    def is_processed(self) -> bool:
        """Готов ли документ к RAG-поиску."""
        return self.status == DocumentStatus.READY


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
    customer_id: UUID = Depends(get_effective_customer_id),
    _=Depends(require_capability(Capability.KNOWLEDGE_READ)),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    return await service.get_documents(customer_id=customer_id)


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
