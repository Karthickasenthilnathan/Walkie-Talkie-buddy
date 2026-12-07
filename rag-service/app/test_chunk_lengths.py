import asyncio
from collections import Counter

from transformers import AutoTokenizer

from app.services.repository_ingestion import RepositoryIngestionService
from app.services.code_parser import (
    parse_source,
    detect_language,
    UnsupportedLanguageError,
)
from app.services.code_chunker import chunk_source
from app.services.embedding_service import MODEL_NAME


INSTALLATION_ID = 188564835
REPOSITORY = "Karthickasenthilnathan/Walkie-Talkie-buddy"

# Diagnostic thresholds only; these do not change your chunker.
THRESHOLDS = (256, 512, 1024, 2048, 4096)


async def main():
    print("\n========== LOADING TOKENIZER ==========")
    print("Model:", MODEL_NAME)

    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_NAME,
        trust_remote_code=True,
    )

    print("Tokenizer loaded.")
    print("Tokenizer model_max_length:", tokenizer.model_max_length)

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
    chunk_records = []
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
        chunks = chunk_source(parsed, max_chunk_tokens=512)

        if chunks:
            parsed_files += 1
            for chunk in chunks:
                chunk_records.append((path, chunk))

    print("Parsed files:", parsed_files)
    print("Unsupported files skipped:", len(unsupported_files))
    print("Chunks inspected:", len(chunk_records))
    print("Configured maximum chunk tokens: 512")

    if not chunk_records:
        raise RuntimeError("No chunks were generated.")

    print("\n========== MEASURING ACTUAL TOKEN LENGTHS ==========")
    print("Using the CodeRankEmbed tokenizer; no embeddings will be generated.")

    measured = []

    # Tokenize one chunk at a time to keep diagnostic memory use low.
    for index, (path, chunk) in enumerate(chunk_records, start=1):
        token_ids = tokenizer.encode(
            chunk.content,
            add_special_tokens=True,
            truncation=False,
        )

        actual_tokens = len(token_ids)

        measured.append({
            "path": path,
            "chunk_type": chunk.chunk_type,
            "name": chunk.qualified_name or chunk.name or "(unnamed)",
            "start_line": chunk.start_line,
            "end_line": chunk.end_line,
            "actual_tokens": actual_tokens,
            "approx_tokens": chunk.token_count,
            "characters": len(chunk.content),
        })

        if index % 25 == 0 or index == len(chunk_records):
            print(f"Measured {index}/{len(chunk_records)} chunks")

        # Release the token ID list before measuring the next chunk.
        del token_ids

    measured.sort(key=lambda item: item["actual_tokens"], reverse=True)
    token_lengths = [item["actual_tokens"] for item in measured]

    print("\n========== CHUNK SIZE SUMMARY ==========")
    print("Total chunks:", len(measured))
    print("Largest actual token count:", max(token_lengths))
    print("Smallest actual token count:", min(token_lengths))
    print("Average actual token count:", round(sum(token_lengths) / len(token_lengths), 1))

    sorted_lengths = sorted(token_lengths)

    def percentile(values, fraction):
        position = round((len(values) - 1) * fraction)
        return values[position]

    print("Median actual token count:", percentile(sorted_lengths, 0.50))
    print("95th percentile:", percentile(sorted_lengths, 0.95))
    print("99th percentile:", percentile(sorted_lengths, 0.99))

    print("\n========== CHUNKS ABOVE THRESHOLDS ==========")
    for threshold in THRESHOLDS:
        count = sum(length > threshold for length in token_lengths)
        print(f"> {threshold:4} tokens: {count}")

    print("\n========== CHUNK TYPE BREAKDOWN ==========")
    type_counts = Counter(item["chunk_type"] for item in measured)
    for chunk_type, count in sorted(type_counts.items()):
        type_lengths = [
            item["actual_tokens"]
            for item in measured
            if item["chunk_type"] == chunk_type
        ]
        print(
            f"{chunk_type:12} count={count:4} "
            f"max_tokens={max(type_lengths):6} "
            f"avg_tokens={sum(type_lengths) / len(type_lengths):8.1f}"
        )

    print("\n========== TOP 20 LARGEST CHUNKS ==========")
    for rank, item in enumerate(measured[:20], start=1):
        print(
            f"\n{rank:2}. {item['actual_tokens']:6} actual tokens "
            f"| {item['approx_tokens']:5} approximate tokens "
            f"| {item['characters']:7} chars"
        )
        print(
            f"    {item['path']} "
            f"[{item['chunk_type']}] "
            f"lines {item['start_line']}-{item['end_line']}"
        )
        print(f"    Name: {item['name']}")

    print("\n========== DIAGNOSTIC COMPLETE ==========")
    print("No embeddings were generated.")
    print("No database records were created or modified.")
    print("Send the complete output so we can choose safe chunking limits.")


if __name__ == "__main__":
    asyncio.run(main())
