"""Filter GitHub repository tree entries before downloading file contents.

This is the server-side counterpart of the local Node.js fileFilter service.
It operates on GitHub paths/tree metadata, not local filesystem paths.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Mapping, Sequence

from pathspec import GitIgnoreSpec


MAX_FILE_SIZE_BYTES = 1 * 1024 * 1024  # Keep in sync with file_validator.py.

BLOCKED_NAMES = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "__pycache__",
        ".next",
        "coverage",
        ".env",
        ".env.local",
        ".env.production",
        "id_rsa",
        "id_ed25519",
        "credentials.json",
        "service-account.json",
    }
)

BLOCKED_EXTENSIONS = frozenset({".pem", ".key", ".p12", ".pfx"})


@dataclass(frozen=True)
class FileFilterResult:
    included: bool
    path: str
    reason: str | None = None


def normalize_repo_path(path: str) -> str:
    """Return a safe, normalized repository-relative POSIX path."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("Repository path must be a non-empty string.")

    normalized = path.replace("\\", "/").strip()

    if normalized.startswith("/"):
        raise ValueError("Absolute paths are not allowed.")

    if len(normalized) >= 2 and normalized[1] == ":":
        raise ValueError("Drive-qualified paths are not allowed.")

    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Path contains an unsafe or empty segment.")

    pure_path = PurePosixPath(normalized)
    if pure_path.is_absolute():
        raise ValueError("Absolute paths are not allowed.")

    return pure_path.as_posix()


def _has_blocked_name(relative_path: str) -> bool:
    for segment in relative_path.split("/"):
        name = segment.lower()

        if name in BLOCKED_NAMES:
            return True

        if name.startswith(".env") and name != ".env.example":
            return True

        if any(name.endswith(extension) for extension in BLOCKED_EXTENSIONS):
            return True

    return False


def _compile_gitignore_specs(
    gitignore_files: Mapping[str, str] | None,
) -> dict[str, GitIgnoreSpec]:
    """Compile {directory: .gitignore text} into specs.

    Keys are repository-relative directories. Use "" for the repository root.
    """
    specs: dict[str, GitIgnoreSpec] = {}

    for directory, contents in (gitignore_files or {}).items():
        if not isinstance(contents, str) or not contents:
            continue

        normalized_directory = (
            "" if directory in {"", "."} else normalize_repo_path(directory)
        )
        specs[normalized_directory] = GitIgnoreSpec.from_lines(contents.splitlines())

    return specs


def _matches_gitignore(path: str, specs: Mapping[str, GitIgnoreSpec]) -> bool:
    """Check applicable root/nested .gitignore rules for a file path.

    This version preserves GitIgnoreSpec's negation result within each spec.
    Parent-directory matches are checked as well, so directory-only patterns
    such as `build/` exclude descendants.
    """
    ignored = False

    for base_directory, spec in sorted(
        specs.items(),
        key=lambda item: (item[0].count("/"), len(item[0])),
    ):
        if base_directory:
            prefix = base_directory + "/"
            if path == base_directory:
                relative_path = ""
            elif path.startswith(prefix):
                relative_path = path[len(prefix):]
            else:
                continue
        else:
            relative_path = path

        if not relative_path:
            continue

        parts = relative_path.split("/")
        candidates = [
            "/".join(parts[:index])
            for index in range(1, len(parts) + 1)
        ]

        for index, candidate in enumerate(candidates):
            # Test directory candidates with a trailing slash, and the final
            # candidate as a file. check_file() reports include=True for an
            # ignore match and include=False for a negation match.
            match_path = candidate + "/" if index < len(candidates) - 1 else candidate
            result = spec.check_file(match_path)
            if result.include is not None:
                ignored = result.include

    return ignored


class SharedFileFilter:
    """Eligibility filter for files discovered through the GitHub Git Trees API."""

    def __init__(
        self,
        *,
        gitignore_files: Mapping[str, str] | None = None,
        max_file_size_bytes: int = MAX_FILE_SIZE_BYTES,
    ) -> None:
        if max_file_size_bytes <= 0:
            raise ValueError("max_file_size_bytes must be greater than zero.")

        self.gitignore_specs = _compile_gitignore_specs(gitignore_files)
        self.max_file_size_bytes = max_file_size_bytes

    def evaluate(self, entry: Mapping[str, Any]) -> FileFilterResult:
        """Evaluate one GitHub tree entry (the object returned in `tree`)."""
        raw_path = entry.get("path")

        try:
            path = normalize_repo_path(raw_path)
        except (TypeError, ValueError) as exc:
            return FileFilterResult(False, str(raw_path or ""), str(exc))

        if entry.get("type") != "blob":
            return FileFilterResult(False, path, "Not a regular Git blob.")

        mode = str(entry.get("mode", ""))
        if mode in {"120000", "160000"}:
            return FileFilterResult(
                False, path, "Symlinks and submodules are not indexed."
            )

        if _has_blocked_name(path):
            return FileFilterResult(
                False, path, "Blocked sensitive file or directory name."
            )

        extension = PurePosixPath(path).suffix.lower()
        if extension in BLOCKED_EXTENSIONS:
            return FileFilterResult(
                False, path, "Blocked sensitive file extension."
            )

        size = entry.get("size")
        if isinstance(size, int) and size > self.max_file_size_bytes:
            return FileFilterResult(False, path, "File exceeds the 1 MB limit.")

        if _matches_gitignore(path, self.gitignore_specs):
            return FileFilterResult(False, path, "Ignored by .gitignore.")

        return FileFilterResult(True, path)

    def filter_tree_entries(
        self,
        entries: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Return eligible GitHub tree entries with normalized paths."""
        eligible: list[dict[str, Any]] = []

        for entry in entries:
            result = self.evaluate(entry)
            if result.included:
                normalized_entry = dict(entry)
                normalized_entry["path"] = result.path
                eligible.append(normalized_entry)

        return eligible
