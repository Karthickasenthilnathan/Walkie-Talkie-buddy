
from fastapi.testclient import TestClient

from app.main import app
from app.api import internal
from app.core.security import verify_internal_service_token

from uuid import UUID


USER_ID = UUID("b8080645-6442-4990-896f-ff901c31705e")
REPOSITORY_ID = UUID("351e9692-2eb0-4690-8803-40813853e12a")


def fake_prepare_repository_query(**kwargs):
    return {
        "prompt": "Mock RAG prompt",
        "sources": [
            {
                "source_id": "S1",
                "file_path": "app/example.py",
                "start_line": 1,
                "end_line": 10,
                "scope": "shared",
            }
        ],
        "context": "Mock context",
        "estimated_tokens": 100,
        "included_chunks": 1,
        "retrieval_counts": {
            "shared_vector": 5,
            "private_vector": 2,
            "shared_keyword": 4,
            "private_keyword": 1,
            "fused": 1,
        },
    }


def fake_generate_response(prompt):
    assert prompt == "Mock RAG prompt"
    return "Mock answer: authentication is handled by the auth module."


def test_internal_query_endpoint(monkeypatch):
    # Avoid embedding, retrieval and Gemini API calls.
    monkeypatch.setattr(
        internal,
        "prepare_repository_query",
        fake_prepare_repository_query,
    )

    monkeypatch.setattr(
        internal,
        "generate_response",
        fake_generate_response,
    )

    # Bypass internal token verification for this isolated test.
    app.dependency_overrides[verify_internal_service_token] = lambda: True

    try:
        with TestClient(app) as client:
            response = client.post(
                "/internal/query",
                json={
                    "user_id": str(USER_ID),
                    "repository_id": str(REPOSITORY_ID),
                    "question": "Where is authentication handled?",
                },
            )

        print("HTTP status:", response.status_code)
        print("Response:", response.json())

        assert response.status_code == 200

        data = response.json()

        assert data["status"] == "success"
        assert data["answer"].startswith("Mock answer:")
        assert data["repository_id"] == str(REPOSITORY_ID)
        assert len(data["sources"]) == 1
        assert data["metadata"]["included_chunks"] == 1

        print("\nPASS: Internal query endpoint returned successfully.")
        print("PASS: Mock Gemini response received.")
        print("PASS: Source metadata returned.")
        print("PASS: Query metadata returned.")

    finally:
        app.dependency_overrides.pop(
            verify_internal_service_token,
            None,
        )

def test_repository_not_found(monkeypatch):
    from unittest.mock import MagicMock

    monkeypatch.setattr(
        internal,
        "prepare_repository_query",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("Query preparation should not run")
        ),
    )

    app.dependency_overrides[verify_internal_service_token] = lambda: True

    # Mock the database repository lookup.
    db = MagicMock()
    db.begin.return_value.__enter__.return_value = None

    result = MagicMock()
    result.mappings.return_value.one_or_none.return_value = None
    db.execute.return_value = result

    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: db

    try:
        with TestClient(app) as client:
            response = client.post(
                "/internal/query",
                json={
                    "user_id": str(USER_ID),
                    "repository_id": str(REPOSITORY_ID),
                    "question": "Where is authentication handled?",
                },
            )

        assert response.status_code == 404
        print("PASS: Unauthorized/nonexistent repository returns 404.")

    finally:
        app.dependency_overrides.pop(verify_internal_service_token, None)
        app.dependency_overrides.pop(get_db, None)


def test_repository_pending_deletion(monkeypatch):
    from unittest.mock import MagicMock

    app.dependency_overrides[verify_internal_service_token] = lambda: True

    db = MagicMock()
    db.begin.return_value.__enter__.return_value = None

    result = MagicMock()
    result.mappings.return_value.one_or_none.return_value = {
        "id": REPOSITORY_ID,
        "full_name": "test/repository",
        "status": "deletion_pending",
    }
    db.execute.return_value = result

    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: db

    try:
        with TestClient(app) as client:
            response = client.post(
                "/internal/query",
                json={
                    "user_id": str(USER_ID),
                    "repository_id": str(REPOSITORY_ID),
                    "question": "Where is authentication handled?",
                },
            )

        assert response.status_code == 409
        print("PASS: Pending deletion repository returns 409.")

    finally:
        app.dependency_overrides.pop(verify_internal_service_token, None)
        app.dependency_overrides.pop(get_db, None)


def test_gemini_unavailable(monkeypatch):
    from unittest.mock import MagicMock

    monkeypatch.setattr(
        internal,
        "prepare_repository_query",
        fake_prepare_repository_query,
    )

    def failing_gemini(prompt):
        raise RuntimeError("Simulated Gemini failure")

    monkeypatch.setattr(
        internal,
        "generate_response",
        failing_gemini,
    )

    app.dependency_overrides[verify_internal_service_token] = lambda: True

    db = MagicMock()
    db.begin.return_value.__enter__.return_value = None

    result = MagicMock()
    result.mappings.return_value.one_or_none.return_value = {
        "id": REPOSITORY_ID,
        "full_name": "test/repository",
        "status": "active",
    }
    db.execute.return_value = result

    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: db

    try:
        with TestClient(app) as client:
            response = client.post(
                "/internal/query",
                json={
                    "user_id": str(USER_ID),
                    "repository_id": str(REPOSITORY_ID),
                    "question": "Where is authentication handled?",
                },
            )

        assert response.status_code == 502
        assert response.json()["detail"] == (
            "The answer generation service is currently unavailable."
        )
        print("PASS: Gemini failure returns safe 502 response.")

    finally:
        app.dependency_overrides.pop(verify_internal_service_token, None)
        app.dependency_overrides.pop(get_db, None)


def test_empty_question():
    app.dependency_overrides[verify_internal_service_token] = lambda: True

    try:
        with TestClient(app) as client:
            response = client.post(
                "/internal/query",
                json={
                    "user_id": str(USER_ID),
                    "repository_id": str(REPOSITORY_ID),
                    "question": "   ",
                },
            )

        assert response.status_code == 400
        print("PASS: Empty question returns 400.")

    finally:
        app.dependency_overrides.pop(verify_internal_service_token, None)
def test_internal_query_by_full_name(monkeypatch):
    monkeypatch.setattr(
        internal,
        "prepare_repository_query",
        fake_prepare_repository_query,
    )

    monkeypatch.setattr(
        internal,
        "generate_response",
        fake_generate_response,
    )

    app.dependency_overrides[verify_internal_service_token] = lambda: True

    try:
        with TestClient(app) as client:
            response = client.post(
                "/internal/query",
                json={
                    "user_id": str(USER_ID),
                    "full_name": "Karthickasenthilnathan/Walkie-Talkie-buddy",
                    "question": "Where is authentication handled?",
                },
            )

        print("HTTP status:", response.status_code)
        print("Response:", response.json())

        assert response.status_code == 200
        assert response.json()["repository_id"] == str(REPOSITORY_ID)
        assert response.json()["repository_name"] == (
            "Karthickasenthilnathan/Walkie-Talkie-buddy"
        )

        print("PASS: Repository resolved using full_name.")

    finally:
        app.dependency_overrides.pop(verify_internal_service_token, None)

if __name__ == "__main__":
    test_internal_query_endpoint()
