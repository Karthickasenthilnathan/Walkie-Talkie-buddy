
import asyncio

from app.services.github_app import GitHubAppService


INSTALLATION_ID = 188564835
REPOSITORY = "Karthickasenthilnathan/Walkie-Talkie-buddy"


async def main():
    github = GitHubAppService()

    # 1. Authenticate GitHub App
    print("1. Authenticating GitHub App...")

    token_data = await github.get_installation_token(
        INSTALLATION_ID
    )

    token = token_data["token"]
    print("Installation token obtained!")

    # 2. Resolve default branch to an immutable commit SHA
    print("\n2. Retrieving latest commit...")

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
    print("Commit SHA:", commit_sha)
    print("Tree SHA:", tree_sha)

    # 3. Retrieve committed file tree
    print("\n3. Retrieving committed file tree...")

    tree_data = await github.get_repository_tree(
        token,
        REPOSITORY,
        tree_sha,
    )

    files = [
        item for item in tree_data["tree"]
        if item["type"] == "blob"
    ]

    print("Files found:", len(files))
    print("Tree truncated:", tree_data.get("truncated"))

    for item in files[:10]:
        print("-", item["path"])

    # 4. Fetch README as raw bytes
    print("\n4. Fetching README.md as raw bytes...")

    raw_content = await github.get_file_content_bytes(
        installation_token=token,
        full_name=REPOSITORY,
        path="README.md",
        commit_sha=commit_sha,
    )

    print("Content type:", type(raw_content))
    print("Content size:", len(raw_content))
    print("Raw preview:", raw_content[:100])

    # 5. Fetch README as decoded text
    print("\n5. Fetching README.md as text...")

    readme = await github.get_file_content(
        token,
        REPOSITORY,
        "README.md",
        commit_sha,
    )

    print("README preview:")
    print(readme[:500])

    # 6. Validate raw bytes
    print("\n6. Testing Python file validator...")

    from app.services.file_validator import validate_github_file

    validation = validate_github_file(
        path="README.md",
        content=raw_content,
    )

    print("Valid:", validation.valid)
    print("Reason:", validation.reason)
    
    if validation.valid:
        print("Decoded text preview:")
        print(validation.text[:200])

    print("\nGitHub retrieval test completed!")


if __name__ == "__main__":
    asyncio.run(main())
