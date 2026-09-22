from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.services.knowledge.rag import RagService
from app.models.phase2 import User

router = APIRouter(prefix="/knowledge/search", tags=["Knowledge Base"])


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Текст поискового запроса")
    top_k: int | None = Field(
        default=None,
        ge=1,
        le=50,
        description="Количество результатов (по умолчанию RAG_TOP_K)",
    )


class SearchResultItem(BaseModel):
    id: UUID
    document_id: UUID
    chunk_index: int
    content: str

    model_config = {"from_attributes": True}


@router.post(
    "",
    summary="Поиск по базе знаний",
    description="Выполняет tenant-safe семантический поиск по чанкам базы знаний.",
)
async def similarity_search(
    body: SearchRequest,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.KNOWLEDGE_READ)),
) -> list[SearchResultItem]:
    service = RagService(db, customer_id)
    results = await service.similarity_search(body.query, body.top_k)
    return [SearchResultItem.model_validate(r) for r in results]
