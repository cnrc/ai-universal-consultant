from uuid import uuid4
from datetime import datetime
import pytest
from fastapi.testclient import TestClient
from fastapi import status, FastAPI
from unittest.mock import MagicMock, patch
import io

from app.api import dependencies as api_dependencies
from app.core.enums import DocumentStatus
from app.core.security import hash_password, create_access_token
from app.integrations.storage.exceptions import ObjectNotFoundError, StorageError
from app.models.phase2 import User, KnowledgeDocument
from app.main import app as real_app

TENANT_A_CUSTOMER_ID = uuid4()
TENANT_A_USER_ID = uuid4()
TENANT_A_EMAIL = "manager_a@test.com"
TENANT_A_PASSWORD = "password_a"
TENANT_A_HASH = hash_password(TENANT_A_PASSWORD)

MOCK_USER_TENANT_A = User(
    id=TENANT_A_USER_ID,
    customer_id=TENANT_A_CUSTOMER_ID,
    email=TENANT_A_EMAIL,
    password_hash=TENANT_A_HASH,
    role="manager",
)

TENANT_B_CUSTOMER_ID = uuid4()
TENANT_B_USER_ID = uuid4()

MOCK_USER_TENANT_B = User(
    id=TENANT_B_USER_ID,
    customer_id=TENANT_B_CUSTOMER_ID,
    email="manager_b@test.com",
    password_hash=TENANT_A_HASH,
    role="manager",
)

TEST_DOC_ID = uuid4()
TEST_FILE_NAME = "manual.pdf"
TEST_FILE_PATH = (
    f"customers/{TENANT_A_CUSTOMER_ID}/knowledge/{TEST_DOC_ID}/{TEST_FILE_NAME}"
)

MOCK_DOCUMENT = KnowledgeDocument(
    id=TEST_DOC_ID,
    customer_id=TENANT_A_CUSTOMER_ID,
    file_name=TEST_FILE_NAME,
    file_path=TEST_FILE_PATH,
    status=DocumentStatus.UPLOADED.value,
    progress=0,
    chunk_count=0,
    embedded_chunk_count=0,
    created_at=datetime.now(),
    updated_at=datetime.now(),
)


@pytest.fixture
def tenant_a_headers() -> dict:
    """Формирует JWT заголовок авторизации для Тенанта А."""
    token = create_access_token(
        data={
            "sub": str(TENANT_A_USER_ID),
            "customer_id": str(TENANT_A_CUSTOMER_ID),
            "role": "manager",
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def tenant_b_headers() -> dict:
    """Формирует JWT заголовок авторизации для Тенанта Б (Чужак)."""
    token = create_access_token(
        data={
            "sub": str(TENANT_B_USER_ID),
            "customer_id": str(TENANT_B_CUSTOMER_ID),
            "role": "manager",
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def test_app() -> FastAPI:
    """Создает изолированное приложение FastAPI для тестов базы знаний."""
    local_app = FastAPI()
    local_app.include_router(real_app.router)
    return local_app


@pytest.fixture
def client(test_app: FastAPI) -> TestClient:
    """Создает клиент для изолированного тестового приложения."""
    return TestClient(test_app)


class TestKnowledgeBaseFlow:

    @patch("sqlalchemy.ext.asyncio.AsyncSession.commit")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.put_bytes")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.delete_object")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.flush")
    def test_upload_document_success(
        self,
        mock_flush,
        mock_delete,
        mock_put,
        mock_execute,
        mock_commit,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        """Проверка критерия: Можно загрузить PDF/TXT/DOCX -> S3 пулл потоков отработал, в БД запись со статусом uploaded."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A

        mock_dup_res = MagicMock()
        mock_dup_res.scalar_one_or_none.return_value = None

        mock_execute.side_effect = [mock_user_res, mock_dup_res]

        files = {
            "file": (
                TEST_FILE_NAME,
                io.BytesIO(b"%PDF-1.5 standard document data stream content"),
                "application/pdf",
            )
        }

        with patch("sqlalchemy.ext.asyncio.AsyncSession.refresh") as mock_refresh:

            async def fake_refresh(*args, **kwargs):
                if len(args) > 1:
                    instance = args[1]
                elif len(args) == 1:
                    instance = args[0]
                else:
                    instance = kwargs.get("instance")
                instance.created_at = datetime.now()
                instance.updated_at = datetime.now()
                return None

            mock_refresh.side_effect = fake_refresh

            response = client.post(
                "/api/v1/knowledge/documents",
                files=files,
                headers=tenant_a_headers,
            )

        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["file_name"] == TEST_FILE_NAME
        assert data["status"] == "uploaded"
        assert data["is_processed"] is False
        assert "knowledge/" in data["file_path"]
        assert mock_put.called, "Метод put_bytes не был вызван для сохранения в S3"

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_upload_document_invalid_extension(
        self, mock_execute, client: TestClient, tenant_a_headers: dict
    ):
        """Проверка критерия: Система возвращает 400 при попытке загрузить запрещенный формат."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_execute.return_value = mock_user_res

        files = {
            "file": (
                "malicious_script.sh",
                io.BytesIO(b"echo 'hack'"),
                "text/x-shellscript",
            )
        }

        response = client.post(
            "/api/v1/knowledge/documents",
            files=files,
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Недопустимый формат файла" in response.json()["detail"]

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_list_documents_tenant_scoped(
        self, mock_execute, client: TestClient, tenant_a_headers: dict
    ):
        """Проверка критерия: Запрос реестра возвращает документы только текущего тенанта."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A

        mock_db_res = MagicMock()
        mock_db_res.scalars.return_value.all.return_value = [MOCK_DOCUMENT]

        mock_execute.side_effect = [mock_user_res, mock_db_res]

        response = client.get("/api/v1/knowledge/documents", headers=tenant_a_headers)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert len(data) == 1
        assert data[0]["file_name"] == TEST_FILE_NAME
        assert data[0]["customer_id"] == str(TENANT_A_CUSTOMER_ID)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_tenant_isolation_get_by_id_denied(
        self, mock_execute, client: TestClient, tenant_b_headers: dict
    ):
        """Проверка критерия (Tenant Isolation): Чужой тенант получает 404 при попытке запросить чужой документ."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_B

        mock_db_res = MagicMock()
        mock_db_res.scalar_one_or_none.return_value = None

        mock_execute.side_effect = [mock_user_res, mock_db_res]

        response = client.get(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}", headers=tenant_b_headers
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert (
            "Документ не найден или у вас нет к нему доступа"
            in response.json()["detail"]
        )

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_tenant_isolation_delete_denied(
        self, mock_execute, client: TestClient, tenant_b_headers: dict
    ):
        """Проверка критерия (Tenant Isolation): Чужой тенант не может инициировать удаление чужого файла."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_B

        mock_db_res = MagicMock()
        mock_db_res.scalar_one_or_none.return_value = None

        mock_execute.side_effect = [mock_user_res, mock_db_res]

        response = client.delete(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}", headers=tenant_b_headers
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.get_bytes")
    def test_download_document_success(
        self,
        mock_get_bytes,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        """Проверка критерия: Скачивание исходного файла отдаёт байты с корректными заголовками."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A

        mock_db_res = MagicMock()
        mock_db_res.scalar_one_or_none.return_value = MOCK_DOCUMENT

        mock_execute.side_effect = [mock_user_res, mock_db_res]

        file_bytes = b"%PDF-1.5 standard document data stream content"
        mock_get_bytes.return_value = file_bytes

        response = client.get(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}/download",
            headers=tenant_a_headers,
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.content == file_bytes
        assert response.headers["content-type"] == "application/pdf"
        assert "manual.pdf" in response.headers["content-disposition"]
        assert response.headers["content-disposition"].startswith("attachment")
        mock_get_bytes.assert_called_once_with(key=TEST_FILE_PATH)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_download_document_tenant_isolation_denied(
        self, mock_execute, client: TestClient, tenant_b_headers: dict
    ):
        """Проверка критерия (Tenant Isolation): Чужой тенант не может скачать чужой файл."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_B

        mock_db_res = MagicMock()
        mock_db_res.scalar_one_or_none.return_value = None

        mock_execute.side_effect = [mock_user_res, mock_db_res]

        response = client.get(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}/download",
            headers=tenant_b_headers,
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert (
            "Документ не найден или у вас нет к нему доступа"
            in response.json()["detail"]
        )

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.get_bytes")
    def test_download_document_storage_object_missing_returns_404(
        self,
        mock_get_bytes,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        """Проверка критерия: Отсутствие файла в хранилище даёт 404."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A

        mock_db_res = MagicMock()
        mock_db_res.scalar_one_or_none.return_value = MOCK_DOCUMENT

        mock_execute.side_effect = [mock_user_res, mock_db_res]

        mock_get_bytes.side_effect = ObjectNotFoundError(
            f"Объект не найден: {TEST_FILE_PATH!r}"
        )

        response = client.get(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}/download",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "Файл документа не найден" in response.json()["detail"]

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.get_bytes")
    def test_download_document_storage_error_returns_500(
        self,
        mock_get_bytes,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        """Проверка критерия: Сбой хранилища при скачивании даёт 500."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A

        mock_db_res = MagicMock()
        mock_db_res.scalar_one_or_none.return_value = MOCK_DOCUMENT

        mock_execute.side_effect = [mock_user_res, mock_db_res]

        mock_get_bytes.side_effect = StorageError("boom")

        response = client.get(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}/download",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_model_constraints_exist_in_database_schema(self):
        """Проверяет структуру Data Layer: в таблице присутствуют UK1 и UK2 для изоляции путей."""
        from sqlalchemy import Table, UniqueConstraint

        table = KnowledgeDocument.__table__
        assert isinstance(table, Table)

        constraints = [c for c in table.constraints if isinstance(c, UniqueConstraint)]

        uk_file_name_exists = any(
            "file_name" in c.columns and "customer_id" in c.columns for c in constraints
        )
        uk_file_path_exists = any(
            "file_path" in c.columns and "customer_id" in c.columns for c in constraints
        )

        assert uk_file_name_exists, "В таблице отсутствует UK1 (customer_id, file_name)"
        assert uk_file_path_exists, "В таблице отсутствует UK2 (customer_id, file_path)"

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.put_bytes")
    def test_upload_document_file_too_large_fails(
        self,
        mock_put,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Проверка критерия: Система возвращает 413, если размер файла превышает лимит."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_execute.return_value = mock_user_res

        monkeypatch.setattr(api_dependencies.settings, "KNOWLEDGE_MAX_FILE_SIZE", 15)
        monkeypatch.setattr(
            api_dependencies.settings, "KNOWLEDGE_ALLOWED_EXTENSIONS", {".pdf"}
        )

        too_large_data = b"%PDF-1.5 too long"
        files = {
            "file": (
                TEST_FILE_NAME,
                io.BytesIO(too_large_data),
                "application/pdf",
            )
        }

        response = client.post(
            "/api/v1/knowledge/documents",
            files=files,
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_413_CONTENT_TOO_LARGE
        assert "Файл слишком большой" in response.json()["detail"]
        mock_put.assert_not_called()

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.put_bytes")
    def test_upload_document_spoofed_magic_bytes_fails(
        self,
        mock_put,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Проверка критерия: Система возвращает 400, если расширение .pdf не соответствует содержимому."""
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_execute.return_value = mock_user_res

        monkeypatch.setattr(
            api_dependencies.settings, "KNOWLEDGE_MAX_FILE_SIZE", 10 * 1024 * 1024
        )
        monkeypatch.setattr(
            api_dependencies.settings, "KNOWLEDGE_ALLOWED_EXTENSIONS", {".pdf"}
        )

        files = {
            "file": (
                TEST_FILE_NAME,
                io.BytesIO(b"echo 'malicious activity inside code script'"),
                "application/pdf",
            )
        }

        response = client.post(
            "/api/v1/knowledge/documents",
            files=files,
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "не соответствует реальному содержимому" in response.json()["detail"]
        mock_put.assert_not_called()


class TestDocumentDeletion:
    """Tests for document deletion including during processing."""

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.delete")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.delete_object")
    def test_delete_ready_document_success(
        self,
        mock_delete_object,
        mock_db_delete,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        doc = MagicMock(spec=KnowledgeDocument)
        doc.id = TEST_DOC_ID
        doc.customer_id = TENANT_A_CUSTOMER_ID
        doc.status = DocumentStatus.READY
        doc.file_path = TEST_FILE_PATH
        doc.parsed_artifact_path = None

        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_doc_res = MagicMock()
        mock_doc_res.scalar_one_or_none.return_value = doc
        mock_execute.side_effect = [mock_user_res, mock_doc_res]

        response = client.delete(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_delete_object.assert_called_once_with(key=TEST_FILE_PATH)
        mock_db_delete.assert_called_once_with(doc)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.delete")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.delete_object")
    @patch("app.services.knowledge.documents.KnowledgeService._cancel_inflight_tasks")
    def test_delete_parsing_document_cancels_tasks(
        self,
        mock_cancel,
        mock_delete_object,
        mock_db_delete,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        doc = MagicMock(spec=KnowledgeDocument)
        doc.id = TEST_DOC_ID
        doc.customer_id = TENANT_A_CUSTOMER_ID
        doc.status = DocumentStatus.PARSING
        doc.file_path = TEST_FILE_PATH
        doc.parsed_artifact_path = None

        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_doc_res = MagicMock()
        mock_doc_res.scalar_one_or_none.return_value = doc
        mock_execute.side_effect = [mock_user_res, mock_doc_res]

        response = client.delete(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_cancel.assert_called_once_with(doc)

    @pytest.mark.parametrize(
        "doc_status",
        [
            DocumentStatus.UPLOADED,
            DocumentStatus.PARSED,
            DocumentStatus.CHUNKED,
            DocumentStatus.EMBEDDED,
        ],
    )
    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.delete")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.delete_object")
    @patch("app.services.knowledge.documents.KnowledgeService._cancel_inflight_tasks")
    def test_delete_checkpoint_status_cancels_tasks(
        self,
        mock_cancel,
        mock_delete_object,
        mock_db_delete,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
        doc_status,
    ):
        """Контрольные точки между стадиями тоже обязаны отменять задачи.

        uploaded/parsed/chunked/embedded выпадали из набора in-flight статусов,
        поэтому delete в этих окнах не вызывал _cancel_inflight_tasks: задача
        уже опубликована, но ещё не стартовала, её BackgroundTask оставался
        pending навсегда (resource_id без FK, reconcile смотрит только на
        processing).
        """
        doc = MagicMock(spec=KnowledgeDocument)
        doc.id = TEST_DOC_ID
        doc.customer_id = TENANT_A_CUSTOMER_ID
        doc.status = doc_status
        doc.file_path = TEST_FILE_PATH
        doc.parsed_artifact_path = None

        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_doc_res = MagicMock()
        mock_doc_res.scalar_one_or_none.return_value = doc
        mock_execute.side_effect = [mock_user_res, mock_doc_res]

        response = client.delete(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_cancel.assert_called_once_with(doc)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.delete")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.delete_object")
    def test_delete_document_with_parsed_artifact(
        self,
        mock_delete_object,
        mock_db_delete,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        parsed_path = TEST_FILE_PATH + ".parsed.txt"
        doc = MagicMock(spec=KnowledgeDocument)
        doc.id = TEST_DOC_ID
        doc.customer_id = TENANT_A_CUSTOMER_ID
        doc.status = DocumentStatus.READY
        doc.file_path = TEST_FILE_PATH
        doc.parsed_artifact_path = parsed_path

        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_doc_res = MagicMock()
        mock_doc_res.scalar_one_or_none.return_value = doc
        mock_execute.side_effect = [mock_user_res, mock_doc_res]

        response = client.delete(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert mock_delete_object.call_count == 2
        mock_delete_object.assert_any_call(key=parsed_path)
        mock_delete_object.assert_any_call(key=TEST_FILE_PATH)

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    @patch("sqlalchemy.ext.asyncio.AsyncSession.delete")
    @patch("app.integrations.storage.s3_client.Boto3S3StorageClient.delete_object")
    def test_delete_failed_document_success(
        self,
        mock_delete_object,
        mock_db_delete,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        doc = MagicMock(spec=KnowledgeDocument)
        doc.id = TEST_DOC_ID
        doc.customer_id = TENANT_A_CUSTOMER_ID
        doc.status = DocumentStatus.FAILED
        doc.file_path = TEST_FILE_PATH
        doc.parsed_artifact_path = None

        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_doc_res = MagicMock()
        mock_doc_res.scalar_one_or_none.return_value = doc
        mock_execute.side_effect = [mock_user_res, mock_doc_res]

        response = client.delete(
            f"/api/v1/knowledge/documents/{TEST_DOC_ID}",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT

    @patch("sqlalchemy.ext.asyncio.AsyncSession.execute")
    def test_delete_nonexistent_document_returns_404(
        self,
        mock_execute,
        client: TestClient,
        tenant_a_headers: dict,
    ):
        mock_user_res = MagicMock()
        mock_user_res.scalars.return_value.first.return_value = MOCK_USER_TENANT_A
        mock_doc_res = MagicMock()
        mock_doc_res.scalar_one_or_none.return_value = None
        mock_execute.side_effect = [mock_user_res, mock_doc_res]

        response = client.delete(
            f"/api/v1/knowledge/documents/{uuid4()}",
            headers=tenant_a_headers,
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
