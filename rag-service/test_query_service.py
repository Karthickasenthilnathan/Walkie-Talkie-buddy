
from unittest.mock import patch

from app.services.query_service import prepare_repository_query


def test_query_service_import():
    assert callable(prepare_repository_query)
    print("PASS: Query service import")


def test_query_service_validation():
    with patch(
        "app.services.query_service.embed_query"
    ) as mock_embed:
        try:
            prepare_repository_query(
                db=None,
                repository_id=None,
                user_id=None,
                question="   ",
            )
            raise AssertionError("Empty question was accepted")
        except ValueError:
            pass

        mock_embed.assert_not_called()

    print("PASS: Empty question rejected before embedding")


if __name__ == "__main__":
    test_query_service_import()
    test_query_service_validation()
    print("\nSUCCESS: Query service basic tests passed!")
