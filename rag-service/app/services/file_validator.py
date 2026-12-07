"""Validate bytes downloaded from GitHub before parsing/chunking."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath


MAX_FILE_SIZE_BYTES = 1 * 1024 * 1024  # 1 MB; keep in sync with file_filter.py.

# Same common binary signatures as the existing Node.js validator.
BINARY_SIGNATURES = (
    b"PK\x03\x04",       # ZIP
    b"\x89PNG",          # PNG
    b"\xff\xd8\xff",     # JPEG
    b"GIF8",             # GIF
    b"%PDF",             # PDF
)


@dataclass(frozen=True)
class FileValidationResult:
    valid: bool
    path: str
    size: int
    extension: str
    text: str | None = None
    reason: str | None = None


def _is_binary(content: bytes) -> bool:
    if any(content.startswith(signature) for signature in BINARY_SIGNATURES):
        return True

    if b"\x00" in content:
        return True

    try:
        content.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return True

    return False


def validate_github_file(
    path: str,
    content: bytes,
    *,
    github_reported_size: int | None = None,
    max_file_size_bytes: int = MAX_FILE_SIZE_BYTES,
) -> FileValidationResult:
    """Validate raw GitHub blob bytes and return decoded UTF-8 text if valid.

    Validate the actual bytes rather than trusting GitHub's size metadata.
    `github_reported_size` is an optional consistency check from the tree/API.
    """
    normalized_path = path.replace("\\", "/") if isinstance(path, str) else ""
    extension = PurePosixPath(normalized_path).suffix.lower()

    if not isinstance(content, bytes):
        return FileValidationResult(
            False, normalized_path, 0, extension,
            reason="File content must be provided as raw bytes.",
        )

    actual_size = len(content)

    if max_file_size_bytes <= 0:
        raise ValueError("max_file_size_bytes must be greater than zero.")

    if github_reported_size is not None and github_reported_size != actual_size:
        return FileValidationResult(
            False, normalized_path, actual_size, extension,
            reason="Downloaded content size does not match GitHub tree metadata.",
        )

    if actual_size > max_file_size_bytes:
        return FileValidationResult(
            False, normalized_path, actual_size, extension,
            reason="File exceeds the 1 MB limit.",
        )

    if _is_binary(content):
        return FileValidationResult(
            False, normalized_path, actual_size, extension,
            reason="Binary file detected or content is not valid UTF-8.",
        )

    # _is_binary already established strict UTF-8 validity.
    text = content.decode("utf-8", errors="strict")

    return FileValidationResult(
        True,
        normalized_path,
        actual_size,
        extension,
        text=text,
    )

def decode_gitignore_content(content: bytes, path: str) -> str:
    """Decode .gitignore content, supporting common BOM encodings."""

    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif content.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        encoding = "utf-8"

    try:
        text = content.decode(encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"{path} has an unsupported text encoding."
        ) from exc

    if "\x00" in text:
        raise ValueError(
            f"{path} contains unexpected null characters."
        )

    return text
