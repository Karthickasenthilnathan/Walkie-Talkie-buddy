
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from tree_sitter import Node, Tree
from tree_sitter_language_pack import get_parser


LANGUAGE_BY_EXTENSION = {
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".py": "python",
}


class UnsupportedLanguageError(ValueError):
    pass


@dataclass(frozen=True)
class ParseIssue:
    node_type: str
    start_line: int
    end_line: int
    message: str


@dataclass(frozen=True)
class ParsedSource:
    path: str
    language: str
    source_bytes: bytes
    tree: Tree

    @property
    def root(self) -> Node:
        return self.tree.root_node

    @property
    def has_errors(self) -> bool:
        return self.root.has_error


def detect_language(file_path: str) -> str:
    normalized_path = file_path.replace("\\", "/")
    filename = normalized_path.rsplit("/", 1)[-1]

    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    language = LANGUAGE_BY_EXTENSION.get(extension)

    if language is None:
        raise UnsupportedLanguageError(
            f"Unsupported source file extension: {extension or '(none)'}"
        )

    return language


def parse_source(file_path: str, content: str | bytes) -> ParsedSource:
    language = detect_language(file_path)

    if isinstance(content, str):
        source_bytes = content.encode("utf-8")
    else:
        source_bytes = content

    if b"\x00" in source_bytes:
        raise ValueError("Binary files cannot be parsed as source code.")

    parser = get_parser(language)
    tree = parser.parse(source_bytes)

    return ParsedSource(
        path=file_path,
        language=language,
        source_bytes=source_bytes,
        tree=tree,
    )


def get_node_text(node: Node, source_bytes: bytes) -> str:
    return source_bytes[node.start_byte:node.end_byte].decode(
        "utf-8",
        errors="replace",
    )


def walk_named_nodes(node: Node) -> Iterator[Node]:
    yield node

    for child in node.named_children:
        yield from walk_named_nodes(child)


def collect_parse_issues(parsed: ParsedSource) -> list[ParseIssue]:
    issues = []

    for node in walk_named_nodes(parsed.root):
        if node.type == "ERROR":
            issues.append(
                ParseIssue(
                    node_type=node.type,
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                    message="Syntax error detected.",
                )
            )

        elif node.is_missing:
            issues.append(
                ParseIssue(
                    node_type=node.type,
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                    message=f"Missing syntax element: {node.type}",
                )
            )

    return issues
