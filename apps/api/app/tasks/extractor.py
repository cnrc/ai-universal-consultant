import hashlib
import io
import logging
import os
from abc import ABC, abstractmethod
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from pathlib import Path
from typing import override

logger = logging.getLogger(__name__)


class TextExtractor(ABC):
    @abstractmethod
    def extract(self, content: bytes) -> str: ...


class TxtExtractor(TextExtractor):
    @override
    def extract(self, content: bytes) -> str:
        return content.decode("utf-8", errors="replace")


class PdfExtractor(TextExtractor):
    @override
    def extract(self, content: bytes) -> str:
        from pypdf import PdfReader

        text_parts: list[str] = []
        reader = PdfReader(io.BytesIO(content))
        for page in reader.pages:
            text_parts.append(page.extract_text() or "")
        return "\n\n".join(text_parts)


class DocxExtractor(TextExtractor):
    @override
    def extract(self, content: bytes) -> str:
        from docx import Document

        text_parts: list[str] = []
        with io.BytesIO(content) as buf:
            doc = Document(buf)
            for paragraph in doc.paragraphs:
                text_parts.append(paragraph.text)
        return "\n".join(text_parts)


_EXTRACTOR_MAP: dict[str, type[TextExtractor]] = {
    ".txt": TxtExtractor,
    ".pdf": PdfExtractor,
    ".docx": DocxExtractor,
}


def get_extractor(file_name: str) -> TextExtractor:
    ext = os.path.splitext(file_name)[1].lower()
    cls = _EXTRACTOR_MAP.get(ext)
    if cls is None:
        raise ValueError(f"Неподдерживаемый формат файла: {ext}")
    return cls()


_PARSE_DEPENDENCIES = ("pypdf", "python-docx")


def get_parser_version() -> str:
    """SHA-256 хеш реализации парсера: исходник этого модуля + версии
    parse-зависимостей (pypdf, python-docx).

    Сохраняется в `KnowledgeDocument.parser_version` вместе с parsed
    artifact; артефакт переиспользуется в chunking только пока хеш
    совпадает с текущим (issue #72).
    """
    hasher = hashlib.sha256()
    hasher.update(Path(__file__).resolve().read_bytes())
    for dist in _PARSE_DEPENDENCIES:
        try:
            hasher.update(f"{dist}=={dist_version(dist)}".encode())
        except PackageNotFoundError:
            hasher.update(f"{dist}==uninstalled".encode())
    return hasher.hexdigest()
