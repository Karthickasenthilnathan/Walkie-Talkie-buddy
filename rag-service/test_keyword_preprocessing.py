
from app.services.retrieval_service import preprocess_keyword_query


QUESTION = "Where is user authentication handled?"


def main():
    primary_terms, expansion_terms = preprocess_keyword_query(QUESTION)

    print("Original query:", QUESTION)
    print("Primary terms:", primary_terms)
    print("Expansion terms:", expansion_terms)

    assert "authentication" in primary_terms
    assert "user" not in primary_terms

    assert "auth" in expansion_terms
    assert "jwt" in expansion_terms
    assert "token" in expansion_terms

    print("\nSUCCESS: Keyword preprocessing passed!")


if __name__ == "__main__":
    main()
