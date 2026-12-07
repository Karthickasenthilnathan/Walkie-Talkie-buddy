import asyncio

from app.services.repository_ingestion import RepositoryIngestionService

INSTALLATION_ID = 188564835
REPOSITORY = "Karthickasenthilnathan/Walkie-Talkie-buddy"


async def main():
    service = RepositoryIngestionService()

    # Step 1: Inspect and filter repository.
    inspection = await service.inspect_repository(
        installation_id=INSTALLATION_ID,
        full_name=REPOSITORY,
    )

    print("Eligible files:", inspection["eligible_files_count"])

    # Step 2: Download and validate eligible files.
    report = await service.download_and_validate(
        installation_id=INSTALLATION_ID,
        inspection_report=inspection,
    )

    print("\n========== DOWNLOAD REPORT ==========")
    print("Total files:", report["total_files"])
    print("Valid files:", report["downloaded_valid"])
    print("Rejected files:", report["validation_rejected"])
    print("Download failures:", report["download_failed"])

    print("\n========== VALID FILES ==========")

    for file in report["valid_files"]:
        print(f"- {file['path']} ({file['size_bytes']} bytes)")

    print("\n========== REJECTED FILES ==========")

    for file in report["rejected_files"]:
        print(f"- {file['path']}: {file['reason']}")

    print("\n========== DOWNLOAD FAILURES ==========")

    for file in report["download_failures"]:
        print(f"- {file['path']}: {file['reason']}")


if __name__ == "__main__":
    asyncio.run(main())