from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any

from app.services.file_filter import (
    BLOCKED_NAMES,
    SharedFileFilter,
)
from app.services.file_validator import (
    decode_gitignore_content,
    validate_github_file,
)
from app.services.github_app import GitHubAppService
from app.services.secret_scanner import SecretScanner


class RepositoryIngestionService:
    def __init__(self):
        self.github = GitHubAppService()
        self.secret_scanner = SecretScanner()

    async def _fetch_gitignore_files(
        self,
        token: str,
        full_name: str,
        tree_entries: list[dict[str, Any]],
    ) -> dict[str, str]:
        """Fetch and decode every eligible .gitignore file in the commit tree."""

        gitignore_entries = [
            entry
            for entry in tree_entries
            if entry.get("type") == "blob"
            and entry.get("path", "").split("/")[-1] == ".gitignore"
            and entry.get("mode") not in {"120000", "160000"}
            and isinstance(entry.get("size"), int)
            and entry["size"] <= 1024 * 1024
        ]

        semaphore = asyncio.Semaphore(5)

        async def fetch_one(entry: dict[str, Any]) -> tuple[str, str]:
            path = entry["path"]
            blob_sha = entry.get("sha")

            if not blob_sha:
                raise ValueError(f"Missing blob SHA for {path}.")

            async with semaphore:
                raw_content = await self.github.get_git_blob_content_bytes(
                    installation_token=token,
                    full_name=full_name,
                    blob_sha=blob_sha,
                )

            if len(raw_content) != entry["size"]:
                raise ValueError(
                    f"Size mismatch for {path}: "
                    f"expected {entry['size']}, got {len(raw_content)}."
                )

            content = decode_gitignore_content(raw_content, path)

            directory = path.rsplit("/", 1)[0] if "/" in path else ""
            return directory, content

        results = await asyncio.gather(
            *(fetch_one(entry) for entry in gitignore_entries)
        )
        return dict(results)

    async def inspect_repository(
        self,
        installation_id: int,
        full_name: str,
    ) -> dict[str, Any]:
        """Inspect and filter a committed repository without downloading source files."""

        # 1. Authenticate GitHub App.
        token_data = await self.github.get_installation_token(installation_id)
        token = token_data["token"]

        # 2. Resolve the default branch to an immutable commit.
        repository = await self.github.get_repository(token, full_name)
        branch = repository["default_branch"]

        commit = await self.github.get_commit(token, full_name, branch)
        commit_sha = commit["sha"]
        tree_sha = commit["commit"]["tree"]["sha"]

        # 3. Retrieve the recursive Git tree.
        tree_data = await self.github.get_repository_tree(
            token,
            full_name,
            tree_sha,
        )

        if tree_data.get("truncated"):
            raise RuntimeError(
                "GitHub returned a truncated repository tree. "
                "Cannot safely continue indexing."
            )

        entries = tree_data.get("tree", [])
        blob_entries = [
            entry for entry in entries if entry.get("type") == "blob"
        ]

        # 4. Collect .gitignore rules from this exact commit tree.
        gitignore_files = await self._fetch_gitignore_files(
            token,
            full_name,
            entries,
        )

        # 5. Initialize the shared-code file filter.
        file_filter = SharedFileFilter(gitignore_files=gitignore_files)

        # 6. Filter files and collect diagnostics.
        eligible: list[dict[str, Any]] = []
        excluded_reasons: Counter[str] = Counter()
        blocked_name_counts: Counter[str] = Counter()
        blocked_name_samples: dict[str, str] = {}

        for entry in blob_entries:
            result = file_filter.evaluate(entry)

            if not result.included:
                excluded_reasons[result.reason] += 1

                if result.reason == "Blocked sensitive file or directory name.":
                    for segment in result.path.split("/"):
                        name = segment.lower()

                        if name in BLOCKED_NAMES:
                            blocked_name_counts[name] += 1
                            blocked_name_samples.setdefault(name, result.path)
                            break

                        if name.startswith(".env"):
                            blocked_name_counts[".env*"] += 1
                            blocked_name_samples.setdefault(".env*", result.path)
                            break

                continue

            # .gitignore files supply filtering rules; they are not indexed.
            if result.path.split("/")[-1] == ".gitignore":
                excluded_reasons["Used for .gitignore rules"] += 1
                continue

            normalized_entry = dict(entry)
            normalized_entry["path"] = result.path
            eligible.append(normalized_entry)

        # 7. Return a report. File counts are based on blobs, not tree entries.
        return {
            "repository": full_name,
            "branch": branch,
            "commit_sha": commit_sha,
            "tree_sha": tree_sha,
            "total_tree_entries": len(entries),
            "total_blob_entries": len(blob_entries),
            "gitignore_files_found": len(gitignore_files),
            "eligible_files_count": len(eligible),
            "excluded_files_count": len(blob_entries) - len(eligible),
            "excluded_reasons": dict(excluded_reasons),
            "blocked_name_counts": dict(blocked_name_counts),
            "blocked_name_samples": blocked_name_samples,
            "eligible_files": eligible,
        }

    async def download_and_validate(
        self,
        installation_id: int,
        inspection_report: dict[str, Any],
        max_concurrency: int = 5,
    ) -> dict[str, Any]:
        """
        Download eligible files from the inspected commit, validate their bytes,
        and scan accepted text for potential secrets.
        """

        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1.")

        token_data = await self.github.get_installation_token(installation_id)
        token = token_data["token"]

        full_name = inspection_report["repository"]
        commit_sha = inspection_report["commit_sha"]
        eligible_files = inspection_report["eligible_files"]

        semaphore = asyncio.Semaphore(max_concurrency)

        valid_files: list[dict[str, Any]] = []
        rejected_files: list[dict[str, Any]] = []
        download_failures: list[dict[str, Any]] = []
        processing_failures: list[dict[str, Any]] = []

        async def process_file(entry: dict[str, Any]) -> dict[str, Any]:
            path = entry["path"]
            blob_sha = entry.get("sha")

            # Download failures are kept separate from validation/scanning errors.
            if not blob_sha:
                return {
                    "status": "download_failed",
                    "path": path,
                    "reason": f"Missing blob SHA for eligible file {path}.",
                }

            try:
                async with semaphore:
                    raw_content = await self.github.get_git_blob_content_bytes(
                        installation_token=token,
                        full_name=full_name,
                        blob_sha=blob_sha,
                    )
            except Exception as exc:
                return {
                    "status": "download_failed",
                    "path": path,
                    "reason": str(exc),
                }

            try:
                validation = validate_github_file(
                    path=path,
                    content=raw_content,
                    github_reported_size=entry.get("size"),
                )

                if not validation.valid:
                    return {
                        "status": "rejected",
                        "path": path,
                        "reason": validation.reason,
                    }

                if not validation.text or not validation.text.strip():
                    return {
                        "status": "rejected",
                        "path": path,
                        "reason": "Empty or whitespace-only file.",
                    }

                # Secret scanning is synchronous; move it off the async event loop.
                secret_report = await asyncio.to_thread(
                    self.secret_scanner.scan_text,
                    filename=path,
                    content=validation.text,
                )

                if secret_report["contains_secrets"]:
                    return {
                        "status": "rejected",
                        "path": path,
                        "reason": "Potential secrets detected; file excluded.",
                        "secret_findings": secret_report["findings"],
                    }

                return {
                    "status": "valid",
                    "path": path,
                    "text": validation.text,
                    "size_bytes": len(raw_content),
                    "sha": blob_sha,
                }

            except Exception as exc:
                return {
                    "status": "processing_failed",
                    "path": path,
                    "reason": str(exc),
                }

        results = await asyncio.gather(
            *(process_file(entry) for entry in eligible_files)
        )

        for result in results:
            status = result["status"]

            if status == "valid":
                valid_files.append(result)
            elif status == "rejected":
                rejected_files.append(result)
            elif status == "download_failed":
                download_failures.append(result)
            else:
                processing_failures.append(result)

        return {
            "repository": full_name,
            "commit_sha": commit_sha,
            "total_files": len(eligible_files),
            "downloaded_valid": len(valid_files),
            "validation_rejected": len(rejected_files),
            "download_failed": len(download_failures),
            "processing_failed": len(processing_failures),
            "valid_files": valid_files,
            "rejected_files": rejected_files,
            "download_failures": download_failures,
            "processing_failures": processing_failures,
        }
