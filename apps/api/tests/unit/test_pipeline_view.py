"""Тесты представления document pipeline: этапы, прогресс, допустимые действия."""

import pytest

from app.core.enums import DocumentErrorCode, DocumentStatus
from app.services.knowledge import pipeline
from app.services.knowledge.pipeline import DocumentAction as A
from app.services.knowledge.pipeline import DocumentStage as S


@pytest.mark.parametrize(
    ("status", "stage"),
    [
        ("uploaded", S.UPLOADED),
        ("parsing", S.PARSING),
        ("parsed", S.CHUNKING),
        ("chunking", S.CHUNKING),
        ("chunked", S.EMBEDDING),
        ("embedding", S.EMBEDDING),
        ("embedded", S.INDEXING),
        ("indexing", S.INDEXING),
        ("ready", S.READY),
        ("failed", S.FAILED),
    ],
)
def test_every_status_maps_to_a_user_visible_stage(status, stage):
    assert pipeline.display_stage(status) == stage


def test_all_document_statuses_are_covered():
    for st in DocumentStatus:
        pipeline.display_stage(st.value)


@pytest.mark.parametrize(
    ("code", "stage"),
    [
        (DocumentErrorCode.PARSE_ERROR, S.PARSING),
        (DocumentErrorCode.CHUNK_ERROR, S.CHUNKING),
        (DocumentErrorCode.EMBEDDING_FAILED, S.EMBEDDING),
        (DocumentErrorCode.INDEX_ERROR, S.INDEXING),
        ("unknown", None),
        (None, None),
    ],
)
def test_failed_stage_from_error_code(code, stage):
    assert pipeline.failed_stage("failed", code) == stage


def test_failed_stage_only_for_failed_documents():
    assert pipeline.failed_stage("ready", "parse_error") is None


class TestProgressPercent:
    def test_embedding_progress_is_refined_by_chunks(self):
        # 173 / 248 -> 50 + 25 * 173 // 248 = 67
        assert pipeline.progress_percent("embedding", 50, 248, 173) == 67

    def test_embedding_bounds(self):
        assert pipeline.progress_percent("embedding", 50, 100, 0) == 50
        assert pipeline.progress_percent("embedding", 50, 100, 100) == 75
        assert pipeline.progress_percent("embedding", 50, 100, 999) == 75

    def test_other_statuses_use_stored_progress(self):
        assert pipeline.progress_percent("chunked", 50, 10, 0) == 50
        assert pipeline.progress_percent("ready", 100, 10, 10) == 100

    def test_embedding_without_chunks_falls_back(self):
        assert pipeline.progress_percent("embedding", 50, 0, 0) == 50


class TestAvailableActions:
    def test_failed_with_chunks_offers_all(self):
        acts = pipeline.available_actions(
            "failed",
            chunk_count=10,
            error_code="embedding_failed",
            content_available=True,
        )
        assert acts == [A.RETRY, A.REPARSE, A.REVECTORIZE, A.VIEW_CONTENT, A.DELETE]

    def test_failed_without_chunks_has_no_revectorize(self):
        acts = pipeline.available_actions(
            "failed", chunk_count=0, error_code="parse_error", content_available=False
        )
        assert A.REVECTORIZE not in acts and A.RETRY in acts and A.REPARSE in acts

    def test_ready(self):
        acts = pipeline.available_actions(
            "ready", chunk_count=5, error_code=None, content_available=True
        )
        assert acts == [A.REPARSE, A.REVECTORIZE, A.VIEW_CONTENT, A.DELETE]

    @pytest.mark.parametrize("status", sorted(s.value for s in pipeline.IN_FLIGHT))
    def test_in_flight_only_allows_delete_and_view(self, status):
        acts = pipeline.available_actions(
            status, chunk_count=5, error_code=None, content_available=False
        )
        assert acts == [A.DELETE]


class TestHasExtractedContent:
    def test_requires_artifact_and_parsed_at(self):
        assert pipeline.has_extracted_content("ready", True, True)
        assert not pipeline.has_extracted_content("ready", False, True)
        assert not pipeline.has_extracted_content("ready", True, False)

    def test_not_available_while_parsing(self):
        assert not pipeline.has_extracted_content("parsing", True, True)
        assert not pipeline.has_extracted_content("uploaded", True, True)
