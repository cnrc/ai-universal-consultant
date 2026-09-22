from app.tasks.extractor import get_parser_version


def test_get_parser_version_is_stable_sha256_hex():
    v1 = get_parser_version()
    v2 = get_parser_version()

    assert v1 == v2
    assert len(v1) == 64
    assert all(c in "0123456789abcdef" for c in v1)
