
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.embedding_service import embed_query
from app.services.retrieval_service import (
    retrieve_shared_chunks,
    retrieve_private_chunks,
    retrieve_shared_keyword_chunks,
    retrieve_private_keyword_chunks,
    resolve_overlay_results,
    rrf_fusion,
)
from app.services.context_builder import (
    build_context,
    build_rag_prompt,
)


DEFAULT_CANDIDATE_K = 50
DEFAULT_TOP_K = 20


def prepare_repository_query(
    db: Session,
    repository_id: UUID,
    user_id: UUID,
    question: str,
    candidate_k: int = DEFAULT_CANDIDATE_K,
    top_k: int = DEFAULT_TOP_K,
    max_context_tokens: int = 10_000,
) -> dict:
    """
    Execute the complete retrieval-to-prompt pipeline.

    The caller must establish the authenticated user's RLS
    context in the same database transaction before calling
    this function.

    This function does not call Gemini.
    """

    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be a non-empty string")

    if (
        not isinstance(candidate_k, int)
        or isinstance(candidate_k, bool)
        or not 1 <= candidate_k <= 100
    ):
        raise ValueError("candidate_k must be between 1 and 100")

    if (
        not isinstance(top_k, int)
        or isinstance(top_k, bool)
        or not 1 <= top_k <= 100
    ):
        raise ValueError("top_k must be between 1 and 100")

    if top_k > candidate_k:
        raise ValueError("top_k cannot exceed candidate_k")

    # 1. Convert the natural-language question into an embedding.
    query_embedding = embed_query(question.strip())

    # 2. Retrieve candidates independently from both scopes
    #    and both retrieval methods.
    shared_vector = retrieve_shared_chunks(
        db=db,
        repository_id=repository_id,
        query_embedding=query_embedding,
        top_k=candidate_k,
    )

    private_vector = retrieve_private_chunks(
        db=db,
        repository_id=repository_id,
        user_id=user_id,
        query_embedding=query_embedding,
        top_k=candidate_k,
    )

    shared_keyword = retrieve_shared_keyword_chunks(
        db=db,
        repository_id=repository_id,
        query=question,
        top_k=candidate_k,
    )

    private_keyword = retrieve_private_keyword_chunks(
        db=db,
        repository_id=repository_id,
        user_id=user_id,
        query=question,
        top_k=candidate_k,
    )

    # 3. Resolve overlays independently for each ranking.
    resolved_vector = resolve_overlay_results(
        db=db,
        repository_id=repository_id,
        user_id=user_id,
        shared_results=shared_vector,
        private_results=private_vector,
    )

    resolved_keyword = resolve_overlay_results(
        db=db,
        repository_id=repository_id,
        user_id=user_id,
        shared_results=shared_keyword,
        private_results=private_keyword,
    )

    # 4. Combine the two globally re-ranked lists with RRF.
    ranked_results = rrf_fusion(
        vector_results=resolved_vector,
        keyword_results=resolved_keyword,
        k=60,
        top_k=top_k,
    )

    # 5. Build bounded, source-labelled repository context.
    context_data = build_context(
        results=ranked_results,
        max_tokens=max_context_tokens,
    )

    # 6. Construct the prompt. No LLM/API call happens here.
    prompt = build_rag_prompt(
        question=question,
        context_data=context_data,
    )

    return {
        "prompt": prompt,
        "sources": context_data["sources"],
        "context": context_data["context"],
        "estimated_tokens": context_data["estimated_tokens"],
        "included_chunks": context_data["included_chunks"],
        "retrieval_counts": {
            "shared_vector": len(shared_vector),
            "private_vector": len(private_vector),
            "shared_keyword": len(shared_keyword),
            "private_keyword": len(private_keyword),
            "resolved_vector": len(resolved_vector),
            "resolved_keyword": len(resolved_keyword),
            "fused": len(ranked_results),
        },
    }
