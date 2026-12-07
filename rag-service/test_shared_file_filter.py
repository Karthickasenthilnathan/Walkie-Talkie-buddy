
import asyncio
from collections import Counter
from pathlib import PurePosixPath

from app.services.github_app import GitHubAppService
from app.services.file_filter import SharedFileFilter


INSTALLATION_ID = 188564835
REPOSITORY = "Karthickasenthilnathan/Walkie-Talkie-buddy"


def decode_gitignore(raw_content: bytes, path: str) -> str:
    """Decode Git ignore files with common BOM encodings."""

    if raw_content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif raw_content.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        encoding = "utf-8"

    try:
        content = raw_content.decode(encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"{path} has an unsupported text encoding."
        ) from exc

    if "\x00" in content:
        raise ValueError(
            f"{path} contains unexpected null characters."
        )

    return content


async def main():
    github = GitHubAppService()

    # 1. Authenticate GitHub App
    print("1. Authenticating GitHub App...")

    token_data = await github.get_installation_token(
        INSTALLATION_ID
    )
    token = token_data["token"]

    print("Installation token obtained!")

    # 2. Resolve repository commit
    print("\n2. Resolving repository commit...")

    repository = await github.get_repository(
        token,
        REPOSITORY,
    )

    branch = repository["default_branch"]

    commit = await github.get_commit(
        token,
        REPOSITORY,
        branch,
    )

    commit_sha = commit["sha"]
    tree_sha = commit["commit"]["tree"]["sha"]

    print("Branch:", branch)
    print("Commit:", commit_sha)

    # 3. Retrieve GitHub repository tree
    print("\n3. Retrieving GitHub tree...")

    tree_data = await github.get_repository_tree(
        token,
        REPOSITORY,
        tree_sha,
    )

    if tree_data.get("truncated"):
        raise RuntimeError(
            "GitHub tree is truncated. "
            "A recursive tree alone is insufficient."
        )

    entries = tree_data["tree"]

    blob_entries = [
        entry for entry in entries
        if entry["type"] == "blob"
    ]

    print("Total tree entries:", len(entries))
    print("Blob entries:", len(blob_entries))

    # 4. Retrieve and validate all .gitignore files
    print("\n4. Retrieving .gitignore files...")

    gitignore_entries = [
        entry for entry in blob_entries
        if PurePosixPath(entry["path"]).name == ".gitignore"
    ]

    gitignore_files = {}

    for entry in gitignore_entries:
        path = entry["path"]

        print("\nFetching:", path)

        # Fetch exact Git blob.
        raw_content = await github.get_git_blob_content_bytes(
            installation_token=token,
            full_name=REPOSITORY,
            blob_sha=entry["sha"],
        )

        print("\n========== BLOB VERIFICATION ==========")
        print("File:", path)
        print("GitHub tree size:", entry.get("size"))
        print("Downloaded byte size:", len(raw_content))
        print("GitHub blob SHA:", entry["sha"])
        print("=======================================")

        # Verify GitHub tree metadata.
        if len(raw_content) != entry.get("size"):
            raise RuntimeError(
                f"Size mismatch for {path}: "
                f"expected {entry.get('size')}, "
                f"got {len(raw_content)}"
            )

        if len(raw_content) > 1024 * 1024:
            raise RuntimeError(
                f"{path} exceeds the 1 MB .gitignore limit."
            )

        # Decode actual text encoding.
        try:
            gitignore_content = decode_gitignore(
                raw_content,
                path,
            )
        except ValueError as exc:
            raise RuntimeError(
                f"Could not decode {path}: {exc}"
            ) from exc

        parent = PurePosixPath(path).parent.as_posix()
        directory = "" if parent == "." else parent

        gitignore_files[directory] = gitignore_content

    print("\nGitignore files loaded:", len(gitignore_files))

    # 5. Filter repository files
    print("\n5. Filtering repository files...")

    file_filter = SharedFileFilter(
        gitignore_files=gitignore_files
    )

    eligible_files = file_filter.filter_tree_entries(
        entries
    )

    # 6. Collect exclusion reasons
    excluded_reasons = Counter()

    for entry in blob_entries:
        result = file_filter.evaluate(entry)

        if not result.included:
            excluded_reasons[result.reason] += 1

    # 7. Diagnostic: inspect excluded file paths
    blocked_samples = []

    for entry in blob_entries:
        result = file_filter.evaluate(entry)

        if not result.included and len(blocked_samples) < 30:
            blocked_samples.append(
                (result.path, result.reason)
            )

    print("\n========== EXCLUDED FILE SAMPLES ==========")

    for path, reason in blocked_samples:
        print(f"{path} -> {reason}")

    # 8. Count exclusions by top-level directory
    top_level_counts = Counter()

    for entry in blob_entries:
        result = file_filter.evaluate(entry)

        if not result.included:
            top_level = result.path.split("/")[0]
            top_level_counts[top_level] += 1

    print("\n========== EXCLUSIONS BY TOP-LEVEL PATH ==========")

    for directory, count in top_level_counts.most_common(20):
        print(f"{directory}: {count}")

    # 9. Display filtering report
    excluded_blob_count = (
        len(blob_entries) - len(eligible_files)
    )

    print("\n========== FILTER REPORT ==========")

    print("Total tree entries:", len(entries))
    print("Regular blobs:", len(blob_entries))
    print("Eligible files:", len(eligible_files))
    print("Excluded blob files:", excluded_blob_count)

    print("\n========== EXCLUSION REASONS ==========")

    for reason, count in excluded_reasons.most_common():
        print(f"{reason}: {count}")

    print("\n========== FIRST 30 ELIGIBLE FILES ==========")

    for entry in eligible_files[:30]:
        print(
            f"- {entry['path']} "
            f"({entry.get('size', 'unknown')} bytes)"
        )

    print("\nShared file filtering test completed!")


if __name__ == "__main__":
    asyncio.run(main())
