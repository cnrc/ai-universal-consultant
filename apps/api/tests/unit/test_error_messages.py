"""Тесты маскирования секретов и пользовательских текстов ошибок."""

import pytest

from app.core.error_messages import public_error_message, redact_secrets


class TestRedactSecrets:
    @pytest.mark.parametrize(
        "raw",
        [
            "GET https://bucket.s3.amazonaws.com/f.xlsx?X-Amz-Signature=abcdef123456&X-Amz-Credential=AKIA",
            "postgresql+asyncpg://user:p4ssw0rd@db:5432/app failed",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig",
            "api_key=sk-live-1234567890abcdef",
            "OpenAI error: sk-proj-abcdefghijklmnop rejected",
            "token: 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        ],
    )
    def test_secret_values_are_removed(self, raw):
        out = redact_secrets(raw)
        for leaked in (
            "p4ssw0rd",
            "X-Amz-Signature=abcdef",
            "eyJhbGciOiJIUzI1NiJ9",
            "1234567890abcdef",
            "sk-proj-abcdefghijklmnop",
            "9f86d081884c7d659a2f",
            "AKIA",
        ):
            assert leaked not in out

    def test_uuid_is_not_masked(self):
        uid = "3f2b8c1e-5a4d-4e7f-9b1a-0c2d3e4f5a6b"
        assert uid in redact_secrets(f"document {uid} missing")


class TestPublicErrorMessage:
    def test_none_when_no_error(self):
        assert public_error_message(None, None) is None

    @pytest.mark.parametrize(
        "code",
        ["parse_error", "chunk_error", "embedding_failed", "index_error", "task_stuck"],
    )
    def test_known_code_returns_friendly_text_without_raw(self, code):
        raw = "Traceback: connect to https://api.example.com/v1?key=SECRET failed"
        msg = public_error_message(code, raw)
        assert msg
        assert "SECRET" not in msg and "Traceback" not in msg and "https" not in msg

    def test_unknown_code_returns_generic_text(self):
        msg = public_error_message("weird_code", "boom password=hunter2")
        assert msg == "Операция завершилась с ошибкой."

    def test_detail_included_only_for_allowlisted_codes_and_redacted(self):
        msg = public_error_message(
            "invalid_price", "row 7: bad price in https://x.io/f?sig=abc"
        )
        assert msg and "row 7" in msg and "sig=abc" not in msg
        assert "row 7" not in (public_error_message("parse_error", "row 7") or "")

    def test_detail_is_truncated(self):
        msg = public_error_message("missing_field", "поле " * 200)
        assert msg and len(msg) < 320
