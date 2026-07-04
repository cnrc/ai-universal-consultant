from app.core.config import settings
from app.integrations.embeddings.hash import embed_text as _hash_embed


async def embed_text(text: str) -> list[float]:
    provider = settings.EMBEDDING_PROVIDER
    if provider == "hash":
        return _hash_embed(text)
    if provider == "openai":
        from app.integrations.embeddings.openai import embed_text as _openai_embed

        return await _openai_embed(text)
    raise ValueError(f"Unknown embedding provider: {provider}")
