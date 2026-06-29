import io
import logging
import os
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class TextExtractor(ABC):
    @abstractmethod
    def extract(self, content: bytes) -> str:
        ...


class TxtExtractor(TextExtractor):
    def extract(self, content: bytes) -> str:
        return content.decode("utf-8", errors="replace")


class PdfExtractor(TextExtractor):
    def extract(self, content: bytes) -> str:
        from pypdf import PdfReader

        text_parts: list[str] = []
        reader = PdfReader(io.BytesIO(content))
        for page in reader.pages:
            text_parts.append(page.extract_text() or "")
        return "\n\n".join(text_parts)


class DocxExtractor(TextExtractor):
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
