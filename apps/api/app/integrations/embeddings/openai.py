from typing import cast

import httpx
from app.core.config import settings

OPENAI_BASE_URL = "https://api.openai.com/v1"


def _build_url() -> str:
    base = (settings.EMBEDDING_API_URL or OPENAI_BASE_URL).rstrip("/")
    return base + "/embeddings"


async def embed_text(text: str) -> list[float]:
    api_key = settings.EMBEDDING_API_KEY
    if not api_key:
        raise ValueError(
            "EMBEDDING_API_KEY не задан. "
            "Укажите его в .env или переменных окружения."
        )

    model = settings.EMBEDDING_MODEL
    url = _build_url()

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={"model": model, "input": text},
        )
        resp.raise_for_status()
        data = resp.json()
        return cast(list[float], data["data"][0]["embedding"])
