
import asyncio
from app.services.repository_ingestion import RepositoryIngestionService


INSTALLATION_ID = 188564835
REPOSITORY = "Karthickasenthilnathan/Walkie-Talkie-buddy"


async def main():
    service = RepositoryIngestionService()

    print("\n========== REPOSITORY INSPECTION ==========")

    inspection = await service.inspect_repository(
        installation_id=INSTALLATION_ID,
        full_name=REPOSITORY,
    )

    print("Repository:", inspection["repository"])
    print("Commit:", inspection["commit_sha"])
    print("Total tree entries:", inspection["total_tree_entries"])
    print("Total blobs:", inspection["total_blob_entries"])
    print("Gitignore files:", inspection["gitignore_files_found"])
    print("Eligible files:", inspection["eligible_files_count"])
    print("Excluded files:", inspection["excluded_files_count"])
    print("Exclusion reasons:", inspection["excluded_reasons"])

    print("\n========== DOWNLOAD & VALIDATION ==========")

    report = await service.download_and_validate(
        installation_id=INSTALLATION_ID,
        inspection_report=inspection,
        max_concurrency=5,
    )

    print("Total files:", report["total_files"])
    print("Valid files:", report["downloaded_valid"])
    print("Rejected files:", report["validation_rejected"])
    print("Download failures:", report["download_failed"])
    print("Processing failures:", report["processing_failed"])

    print("\n========== REJECTED FILES ==========")

    for file in report["rejected_files"][:15]:
        print(file["path"], "->", file["reason"])

    print("\n========== DOWNLOAD FAILURES ==========")

    for file in report["download_failures"][:10]:
        print(file["path"], "->", file["reason"])

    print("\n========== PROCESSING FAILURES ==========")

    for file in report["processing_failures"][:10]:
        print(file["path"], "->", file["reason"])

    print("\n========== VALID FILE SAMPLES ==========")

    for file in report["valid_files"][:10]:
        print(file["path"], "->", file["size_bytes"], "bytes")

    print("\nIngestion test completed.")


if __name__ == "__main__":
    asyncio.run(main())
