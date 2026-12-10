"""Единый обзор фоновых операций (центр задач)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from app.core.enums import TaskStatus
from app.models.phase2 import KnowledgeDocument
from app.models.tasks import BackgroundTask
from app.services.operations import (
    OperationsService,
    compute_revision,
    document_to_operation,
    task_to_operation,
)

NOW = datetime.now(timezone.utc)


def _doc(status, **over):
    d = MagicMock(spec=KnowledgeDocument)
    d.id = uuid4()
    d.file_name = "catalog.pdf"
    d.status = status
    d.progress = 50
    d.chunk_count = 248
    d.embedded_chunk_count = 173
    d.error_code = None
    d.error_message = None
    d.started_at = NOW
    d.finished_at = None
    d.updated_at = NOW
    for k, v in over.items():
        setattr(d, k, v)
    return d


def _task(**over):
    t = MagicMock(spec=BackgroundTask)
    t.id = str(uuid4())
    t.type = "price_import"
    t.resource_id = str(uuid4())
    t.stage = "import_rows"
    t.progress = 40
    t.status = "processing"
    t.error_code = None
    t.error_message = None
    t.started_at = NOW
    t.finished_at = None
    t.updated_at = NOW
    for k, v in over.items():
        setattr(t, k, v)
    return t


class TestDocumentOperation:
    def test_embedding_shows_chunk_progress(self):
        op = document_to_operation(_doc("embedding"))
        assert (op.status, op.stage) == (TaskStatus.PROCESSING, "embedding")
        assert (op.progress_current, op.progress_total) == (173, 248)
        assert op.progress_percent == 67
        assert not op.retryable

    def test_uploaded_is_pending(self):
        assert document_to_operation(_doc("uploaded", chunk_count=0)).status == (
            TaskStatus.PENDING
        )

    def test_failed_is_retryable_and_reports_failed_stage_without_raw_error(self):
        op = document_to_operation(
            _doc(
                "failed",
                error_code="embedding_failed",
                error_message="boom https://x.io?key=SECRET",
            )
        )
        assert op.status == TaskStatus.FAILED and op.retryable
        assert op.stage == "embedding"
        assert "SECRET" not in (op.error_message or "")

    def test_ready_keeps_result_counts(self):
        # embedded_chunk_count=0: векторизация пропущена как неизменившаяся,
        # но готовый документ всё равно показывает 248 / 248.
        op = document_to_operation(
            _doc("ready", progress=100, embedded_chunk_count=0, finished_at=NOW)
        )
        assert op.status == TaskStatus.COMPLETED
        assert (op.progress_current, op.progress_total) == (248, 248)


class TestTaskOperation:
    def test_title_has_file_name_and_no_internal_id(self):
        task = _task()
        op = task_to_operation(task, "prices q3.xlsx")
        assert op.title == "Импорт прайса: prices q3.xlsx"
        assert task.resource_id not in op.model_dump_json()

    def test_title_without_file_name_is_plain(self):
        assert task_to_operation(_task()).title == "Импорт прайса"

    def test_failed_import_error_is_sanitized(self):
        op = task_to_operation(
            _task(
                status="failed",
                error_code="unexpected_error",
                error_message="Bearer abc.def.ghi leaked",
            )
        )
        assert "abc.def" not in (op.error_message or "")


class TestRevision:
    def test_changes_with_progress_but_not_with_updated_at(self):
        a = document_to_operation(_doc("embedding", embedded_chunk_count=10))
        b = a.model_copy(update={"updated_at": NOW + timedelta(seconds=5)})
        c = a.model_copy(update={"progress_current": 11})
        assert compute_revision([a]) == compute_revision([b])
        assert compute_revision([a]) != compute_revision([c])


class TestOverview:
    def _db(self, active_docs=(), recent_docs=(), active_tasks=(), recent_tasks=()):
        """Порядок запросов: активные доки, недавние доки, активные задачи, недавние задачи,
        затем (если есть задачи) имена файлов импорта."""
        db = MagicMock()
        results = []
        for rows in (active_docs, recent_docs, active_tasks, recent_tasks):
            r = MagicMock()
            r.scalars.return_value.all.return_value = list(rows)
            results.append(r)
        # 5-й запрос (только если есть задачи импорта): имена файлов.
        names = MagicMock()
        names.all.return_value = []
        results.append(names)
        db.execute = AsyncMock(side_effect=results)
        return db

    async def test_splits_active_and_recent(self):
        db = self._db(
            active_docs=[_doc("embedding")],
            recent_docs=[
                _doc("failed", error_code="parse_error", finished_at=NOW),
                _doc("ready", finished_at=NOW),
            ],
            active_tasks=[_task()],
            recent_tasks=[_task(status="completed", finished_at=NOW, progress=100)],
        )
        out = await OperationsService(db).overview(uuid4())

        assert len(out.active) == 2  # embedding + processing import
        assert {o.status for o in out.recent} == {
            TaskStatus.FAILED,
            TaskStatus.COMPLETED,
        }
        assert out.revision

    async def test_capabilities_exclude_sources(self):
        db = self._db()
        out = await OperationsService(db).overview(
            uuid4(), include_documents=False, include_imports=False
        )
        assert (out.active, out.recent) == ([], [])
        db.execute.assert_not_awaited()

    async def test_only_documents_runs_two_queries(self):
        db = self._db()
        await OperationsService(db).overview(uuid4(), include_imports=False)
        assert db.execute.await_count == 2

    async def test_recent_is_limited_after_merge(self):
        docs = [_doc("ready", finished_at=NOW - timedelta(minutes=i)) for i in range(5)]
        tasks = [
            _task(status="completed", finished_at=NOW - timedelta(minutes=i, seconds=1))
            for i in range(5)
        ]
        out = await OperationsService(
            self._db(recent_docs=docs, recent_tasks=tasks)
        ).overview(uuid4(), recent_limit=5)
        assert len(out.recent) == 5

    async def test_history_window_and_limit_are_in_sql(self):
        """Окно в 7 дней и recent_limit должны быть в запросе, а не в Python."""
        db = self._db()
        await OperationsService(db).overview(uuid4(), recent_limit=7)
        stmts = [c.args[0] for c in db.execute.await_args_list]
        compiled = [s.compile() for s in stmts]
        sql = [str(c) for c in compiled]
        # 1: активные доки; 2: недавние доки; 3: активные задачи; 4: недавние задачи
        for i in (1, 3):  # недавние: окно по времени + LIMIT
            assert "coalesce" in sql[i].lower()
            assert "LIMIT" in sql[i]
            assert 7 in compiled[i].params.values()
        # у упавших документов тоже есть окно (раньше его не было)
        assert "finished_at" in sql[1] and ">=" in sql[1]
        for i in (0, 2):  # активные: ограничены ACTIVE_LIMIT, без окна
            assert "LIMIT" in sql[i]
            assert ">=" not in sql[i]
