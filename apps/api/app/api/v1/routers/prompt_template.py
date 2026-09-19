from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_effective_customer_id,
    require_capability,
)
from app.core.capabilities import Capability
from app.schemas.prompt_template import (
    PromptTemplateCreate,
    PromptTemplateUpdate,
    PromptTemplateResponse,
)
from app.services.prompt_template import PromptTemplateService
from app.models.phase2 import User

router = APIRouter(
    prefix="/prompt-templates",
    tags=["Prompt Templates"],
)


@router.get(
    "/",
    summary="Список шаблонов промптов",
    description="Возвращает список шаблонов системных промптов текущей организации.",
    response_model=list[PromptTemplateResponse],
    status_code=status.HTTP_200_OK,
)
async def list_prompt_templates(
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PROMPTS_READ)),
) -> list[PromptTemplateResponse]:
    service = PromptTemplateService(db, customer_id)
    templates = await service.list()
    return [PromptTemplateResponse.model_validate(t) for t in templates]


@router.post(
    "/",
    summary="Создать шаблон промпта",
    description="Создаёт новый шаблон системного промпта.",
    response_model=PromptTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_prompt_template(
    data: PromptTemplateCreate,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PROMPTS_MANAGE)),
) -> PromptTemplateResponse:
    service = PromptTemplateService(db, customer_id)
    template = await service.create(data)
    return PromptTemplateResponse.model_validate(template)


@router.get(
    "/{template_id}",
    summary="Получить шаблон промпта",
    description="Возвращает шаблон по ID (только из своей организации).",
    response_model=PromptTemplateResponse,
    status_code=status.HTTP_200_OK,
)
async def get_prompt_template(
    template_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PROMPTS_READ)),
) -> PromptTemplateResponse:
    service = PromptTemplateService(db, customer_id)
    template = await service.get(template_id)
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prompt template not found",
        )
    return PromptTemplateResponse.model_validate(template)


@router.patch(
    "/{template_id}",
    summary="Обновить шаблон промпта",
    description="Обновляет шаблон системного промпта.",
    response_model=PromptTemplateResponse,
    status_code=status.HTTP_200_OK,
)
async def update_prompt_template(
    template_id: UUID,
    data: PromptTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PROMPTS_MANAGE)),
) -> PromptTemplateResponse:
    service = PromptTemplateService(db, customer_id)
    template = await service.update(template_id, data)
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prompt template not found",
        )
    return PromptTemplateResponse.model_validate(template)


@router.delete(
    "/{template_id}",
    summary="Удалить шаблон промпта",
    description="Удаляет шаблон промпта (только из своей организации).",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_prompt_template(
    template_id: UUID,
    db: AsyncSession = Depends(get_db),
    customer_id: UUID = Depends(get_effective_customer_id),
    _: User = Depends(require_capability(Capability.PROMPTS_MANAGE)),
) -> None:
    service = PromptTemplateService(db, customer_id)
    deleted = await service.delete(template_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prompt template not found",
        )
