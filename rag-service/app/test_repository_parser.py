import asyncio
from collections import Counter

from app.services.repository_ingestion import RepositoryIngestionService
from app.services.code_parser import (
    parse_source,
    collect_parse_issues,
    detect_language,
    UnsupportedLanguageError,
)
from app.services.code_chunker import chunk_source


INSTALLATION_ID = 188564835
REPOSITORY = "Karthickasenthilnathan/Walkie-Talkie-buddy"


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

    print("\n========== PARSING & CHUNKING ==========")

    parsed_count = 0
    unsupported_files = []
    parse_failures = []
    chunk_failures = []
    language_counts = Counter()
    chunk_type_counts = Counter()
    total_chunks = 0
    total_parse_issues = 0
    sample_results = []

    for file in report["valid_files"]:
        path = file["path"]
        content = file["text"]

        try:
            language = detect_language(path)
        except UnsupportedLanguageError:
            unsupported_files.append(path)
            continue

        try:
            parsed = parse_source(path, content)
            issues = collect_parse_issues(parsed)
        except Exception as exc:
            parse_failures.append({
                "path": path,
                "reason": str(exc),
            })
            continue

        try:
            chunks = chunk_source(parsed, max_chunk_tokens=1200)
            if not chunks:
                raise ValueError("No chunks generated.")
        except Exception as exc:
            chunk_failures.append({
                "path": path,
                "reason": str(exc),
            })
            continue

        parsed_count += 1
        language_counts[language] += 1
        total_parse_issues += len(issues)
        total_chunks += len(chunks)

        for chunk in chunks:
            chunk_type_counts[chunk.chunk_type] += 1

        if len(sample_results) < 15:
            sample_results.append({
                "path": path,
                "language": language,
                "chunks": len(chunks),
                "parse_issues": len(issues),
                "chunk_types": dict(Counter(
                    chunk.chunk_type for chunk in chunks
                )),
            })

    print("Successfully parsed files:", parsed_count)
    print("Unsupported files skipped:", len(unsupported_files))
    print("Parse failures:", len(parse_failures))
    print("Chunking failures:", len(chunk_failures))
    print("Total chunks generated:", total_chunks)
    print("Total parse issues:", total_parse_issues)

    print("\n========== LANGUAGES ==========")
    for language, count in language_counts.items():
        print(f"{language}: {count}")

    print("\n========== CHUNK TYPES ==========")
    for chunk_type, count in chunk_type_counts.items():
        print(f"{chunk_type}: {count}")

    print("\n========== SAMPLE FILE RESULTS ==========")
    for result in sample_results:
        print(result)

    print("\n========== UNSUPPORTED FILE SAMPLES ==========")
    for path in unsupported_files[:15]:
        print(path)

    print("\n========== PARSE FAILURE SAMPLES ==========")
    for item in parse_failures[:10]:
        print(item["path"], "->", item["reason"])

    print("\n========== CHUNKING FAILURE SAMPLES ==========")
    for item in chunk_failures[:10]:
        print(item["path"], "->", item["reason"])

    print("\nParsing and chunking test completed.")


if __name__ == "__main__":
    asyncio.run(main())
