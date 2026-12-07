import asyncio
import math
from collections import Counter

from app.services.repository_ingestion import RepositoryIngestionService
from app.services.code_parser import (
    parse_source,
    detect_language,
    UnsupportedLanguageError,
)
from app.services.code_chunker import chunk_source
from app.services.embedding_service import (
    embed_code_batch,
    EXPECTED_DIMENSION,
    MODEL_NAME,
)


INSTALLATION_ID = 188564835
REPOSITORY = "Karthickasenthilnathan/Walkie-Talkie-buddy"
BATCH_SIZE = 8


async def main():
    ingestion = RepositoryIngestionService()

    print("\n========== REPOSITORY INGESTION ==========")
    inspection = await ingestion.inspect_repository(
        installation_id=INSTALLATION_ID,
        full_name=REPOSITORY,
    )
    report = await ingestion.download_and_validate(
        installation_id=INSTALLATION_ID,
        inspection_report=inspection,
        max_concurrency=5,
    )
    print("Validated files:", report["downloaded_valid"])

    print("\n========== PARSE & CHUNK ==========")
    all_chunks = []
    parsed_files = 0
    unsupported_files = []

    for file in report["valid_files"]:
        path = file["path"]

        try:
            detect_language(path)
        except UnsupportedLanguageError:
            unsupported_files.append(path)
            continue

        parsed = parse_source(path, file["text"])
        chunks = chunk_source(parsed, max_chunk_tokens=1200)

        if chunks:
            parsed_files += 1
            all_chunks.extend(chunks)

    print("Parsed files:", parsed_files)
    print("Unsupported files skipped:", len(unsupported_files))
    print("Chunks to embed:", len(all_chunks))
    print("Embedding model:", MODEL_NAME)
    print("Expected dimensions:", EXPECTED_DIMENSION)
    print("Batch size:", BATCH_SIZE)

    if not all_chunks:
        raise RuntimeError("No chunks available for embedding.")

    print("\n========== GENERATING EMBEDDINGS ==========")
    chunk_texts = [chunk.content for chunk in all_chunks]
    embeddings = []

    for start in range(0, len(chunk_texts), BATCH_SIZE):
        batch = chunk_texts[start:start + BATCH_SIZE]
        batch_vectors = embed_code_batch(
            batch,
            batch_size=BATCH_SIZE,
        )
        embeddings.extend(batch_vectors)

        print(
            f"Embedded {len(embeddings)}/{len(chunk_texts)} chunks"
        )

    print("\n========== VALIDATING EMBEDDINGS ==========")

    if len(embeddings) != len(all_chunks):
        raise ValueError(
            f"Chunk/vector count mismatch: "
            f"{len(all_chunks)} chunks, {len(embeddings)} vectors."
        )

    invalid_dimensions = []
    invalid_values = []
    invalid_norms = []

    for index, vector in enumerate(embeddings):
        if len(vector) != EXPECTED_DIMENSION:
            invalid_dimensions.append((index, len(vector)))
            continue

        if not all(math.isfinite(value) for value in vector):
            invalid_values.append(index)
            continue

        norm = math.sqrt(sum(value * value for value in vector))
        if not math.isclose(norm, 1.0, rel_tol=1e-3, abs_tol=1e-3):
            invalid_norms.append((index, norm))

    print("Chunks:", len(all_chunks))
    print("Vectors:", len(embeddings))
    print("Invalid dimensions:", len(invalid_dimensions))
    print("Non-finite vectors:", len(invalid_values))
    print("Non-normalized vectors:", len(invalid_norms))

    print("\n========== SAMPLE EMBEDDINGS ==========")
    for index in range(min(3, len(embeddings))):
        print({
            "chunk": all_chunks[index].qualified_name,
            "type": all_chunks[index].chunk_type,
            "dimension": len(embeddings[index]),
            "first_5_values": embeddings[index][:5],
        })

    if invalid_dimensions or invalid_values or invalid_norms:
        raise RuntimeError("Embedding validation failed.")

    print("\nSUCCESS: all chunks were embedded and validated.")


if __name__ == "__main__":
    asyncio.run(main())
