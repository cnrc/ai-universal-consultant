import hashlib
import math


def _hash_to_float(text: str, dim_index: int) -> float:
    seed = f"{text}:{dim_index}"
    h = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return (int(h[:16], 16) / 2**64) * 2 - 1


def embed_text(text: str, dimensions: int = 1536) -> list[float]:
    vec = [_hash_to_float(text, i) for i in range(dimensions)]
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec
