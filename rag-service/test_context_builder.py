
from app.services.context_builder import (
    build_context,
    build_rag_prompt,
)


def sample_result(chunk_id, path, content, scope="shared"):
    return {
        "chunk_id": chunk_id,
        "path": path,
        "content": content,
        "start_line": 10,
        "end_line": 20,
        "name": "authenticate",
        "qualified_name": "AuthService.authenticate",
        "chunk_type": "function",
        "language": "python",
        "commit_sha": "abc123",
        "scope": scope,
        "rrf_score": 0.03,
        "vector_rank": 1,
        "keyword_rank": 2,
    }


def test_context_builder():
    results = [
        sample_result(
            "chunk-1",
            "app/services/auth.py",
            "def authenticate(token):\n    return verify(token)",
        ),
        sample_result(
            "chunk-2",
            "app/core/security.py",
            "def verify(token):\n    return True",
            scope="overlay",
        ),
    ]

    data = build_context(results, max_tokens=2000)

    assert data["included_chunks"] == 2
    assert len(data["sources"]) == 2

    assert data["sources"][0]["source_id"] == "S1"
    assert data["sources"][1]["source_id"] == "S2"

    assert "app/services/auth.py" in data["context"]
    assert "app/core/security.py" in data["context"]

    assert "Scope: shared" in data["context"]
    assert "Scope: overlay" in data["context"]

    print("PASS: Context formatting")
    print("PASS: Source identification")
    print("PASS: Shared/overlay distinction")


def test_token_budget():
    results = [
        sample_result(
            "chunk-1",
            "large.py",
            "x" * 10000,
        ),
        sample_result(
            "chunk-2",
            "small.py",
            "def hello(): pass",
        ),
    ]

    data = build_context(results, max_tokens=100)

    assert data["estimated_tokens"] <= 100
    assert data["included_chunks"] == 1
    assert data["sources"][0]["chunk_id"] == "chunk-2"

    print("PASS: Token budget enforced")
    print("PASS: Oversized chunk skipped")


def test_prompt_builder():
    context_data = build_context([
        sample_result(
            "chunk-1",
            "app/auth.py",
            "def authenticate(): pass",
        )
    ])

    prompt = build_rag_prompt(
        "Where is authentication handled?",
        context_data,
    )

    assert "Where is authentication handled?" in prompt
    assert "app/auth.py" in prompt
    assert "S1" in prompt
    assert "untrusted data" in prompt

    print("PASS: RAG prompt construction")


if __name__ == "__main__":
    test_context_builder()
    test_token_budget()
    test_prompt_builder()

    print("\nSUCCESS: All context builder tests passed!")
