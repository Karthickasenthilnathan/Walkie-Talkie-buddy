from __future__ import annotations

import hashlib
from functools import lru_cache
from dataclasses import dataclass

from transformers import AutoTokenizer
from tree_sitter import Node

from app.services.code_parser import ParsedSource, get_node_text
from app.services.embedding_service import MODEL_NAME


# Keep chunks comfortably below CodeRankEmbed's 8192-token context limit.
# A 512-token ceiling also keeps CPU attention memory manageable.
DEFAULT_MAX_CHUNK_TOKENS = 512
SPECIAL_TOKEN_RESERVE = 8


@dataclass
class ChunkDraft:
    chunk_type: str
    name: str | None
    qualified_name: str | None
    signature: str | None
    language: str
    start_line: int
    end_line: int
    content: str
    content_hash: str
    token_count: int
    search_text: str
    parent_index: int | None = None
    subchunk_index: int | None = None


@lru_cache(maxsize=1)
def get_code_tokenizer():
    """Load the exact tokenizer used by CodeRankEmbed once per process."""
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_NAME,
        trust_remote_code=True,
    )

    if not tokenizer.is_fast:
        raise RuntimeError(
            "CodeRankEmbed tokenizer must be a fast tokenizer to split "
            "chunks safely using character offsets."
        )

    return tokenizer


def count_tokens(content: str) -> int:
    """Count actual CodeRankEmbed tokens, including special tokens."""
    if not content:
        return 0

    return len(
        get_code_tokenizer().encode(
            content,
            add_special_tokens=True,
            truncation=False,
        )
    )


def calculate_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def get_node_name(node: Node, source: bytes) -> str | None:
    name_node = node.child_by_field_name("name")

    if name_node is None:
        return None

    return get_node_text(name_node, source)


def get_signature(node: Node, source: bytes) -> str:
    body = node.child_by_field_name("body")

    if body is None:
        return get_node_text(node, source).splitlines()[0].strip()

    return source[node.start_byte:body.start_byte].decode(
        "utf-8",
        errors="replace",
    ).strip()


def make_chunk(
    *,
    chunk_type: str,
    name: str | None,
    qualified_name: str | None,
    signature: str | None,
    language: str,
    node: Node | None,
    content: str,
    parent_index: int | None,
) -> ChunkDraft:
    lines = content.splitlines()

    start_line = node.start_point.row + 1 if node else 1
    end_line = node.end_point.row + 1 if node else len(lines)

    search_text = " ".join(
        part for part in [qualified_name, signature, content] if part
    )

    return ChunkDraft(
        chunk_type=chunk_type,
        name=name,
        qualified_name=qualified_name,
        signature=signature,
        language=language,
        start_line=start_line,
        end_line=end_line,
        content=content,
        content_hash=calculate_hash(content),
        token_count=count_tokens(content),
        search_text=search_text,
        parent_index=parent_index,
    )


def _split_text_by_tokens(
    content: str,
    max_tokens: int,
) -> list[tuple[str, int, int]]:
    """
    Split text using CodeRankEmbed tokenizer offsets.

    Returns (text, character_start, character_end) tuples. Character offsets
    preserve the original source text rather than reconstructing it by decode().
    """
    if not content:
        return []

    tokenizer = get_code_tokenizer()
    encoded = tokenizer(
        content,
        add_special_tokens=False,
        truncation=False,
        return_offsets_mapping=True,
    )

    offsets = encoded["offset_mapping"]

    if not offsets:
        return [(content, 0, len(content))]

    pieces: list[tuple[str, int, int]] = []
    token_start = 0
    char_start = 0

    while token_start < len(offsets):
        token_end = min(token_start + max_tokens, len(offsets))

        # Prefer ending at a newline near the token limit. This avoids
        # unnecessary mid-line splits while still enforcing the token cap.
        if token_end < len(offsets):
            search_start = max(token_start + 1, token_end - 64)
            candidate_end = None

            for candidate in range(token_end - 1, search_start - 1, -1):
                candidate_char_end = offsets[candidate][1]
                if "\n" in content[offsets[candidate][0]:candidate_char_end]:
                    candidate_end = candidate + 1
                    break

            if candidate_end is not None and candidate_end > token_start:
                token_end = candidate_end

        char_end = (
            offsets[token_end - 1][1]
            if token_end > token_start
            else len(content)
        )

        # Keep any whitespace between token spans with the current piece.
        if token_end == len(offsets):
            char_end = len(content)

        if char_end <= char_start:
            # Defensive fallback for unusual tokenizer offset mappings.
            char_end = offsets[token_end - 1][1]

        piece = content[char_start:char_end]

        if piece:
            pieces.append((piece, char_start, char_end))

        char_start = char_end
        token_start = token_end

    # Include any trailing characters not represented by tokenizer offsets.
    if char_start < len(content):
        if pieces:
            previous, start, _ = pieces[-1]
            pieces[-1] = (content[start:], start, len(content))
        else:
            pieces.append((content, 0, len(content)))

    return pieces


def split_chunk(
    chunk: ChunkDraft,
    max_tokens: int,
) -> list[ChunkDraft]:
    """
    Replace an oversized module/class/function/method with bounded subchunks.
    The original oversized parent is not returned for embedding.
    """
    # Reserve room for model-added special tokens.
    content_token_budget = max(1, max_tokens - SPECIAL_TOKEN_RESERVE)

    if chunk.token_count <= max_tokens:
        return [chunk]

    pieces = _split_text_by_tokens(
        chunk.content,
        max_tokens=content_token_budget,
    )

    subchunks: list[ChunkDraft] = []

    for index, (content, char_start, char_end) in enumerate(pieces, start=1):
        prefix = chunk.content[:char_start]
        start_line = chunk.start_line + prefix.count("\n")
        end_line = start_line + content.count("\n")

        qualified_name = (
            f"{chunk.qualified_name}.part_{index}"
            if chunk.qualified_name
            else None
        )

        search_text = " ".join(
            part
            for part in [qualified_name, chunk.signature, content]
            if part
        )

        subchunks.append(
            ChunkDraft(
                chunk_type="subchunk",
                name=f"{chunk.name or 'chunk'}_part_{index}",
                qualified_name=qualified_name,
                signature=chunk.signature,
                language=chunk.language,
                start_line=start_line,
                end_line=end_line,
                content=content,
                content_hash=calculate_hash(content),
                token_count=count_tokens(content),
                search_text=search_text,
                parent_index=chunk.parent_index,
                subchunk_index=index,
            )
        )

    # Validate the invariant before returning chunks to the embedding pipeline.
    oversized = [
        part.token_count
        for part in subchunks
        if part.token_count > max_tokens
    ]

    if oversized:
        raise RuntimeError(
            "Tokenizer-aware chunk splitting produced chunks over the "
            f"{max_tokens}-token limit: {oversized[:5]}"
        )

    return subchunks


def chunk_source(
    parsed: ParsedSource,
    max_chunk_tokens: int = DEFAULT_MAX_CHUNK_TOKENS,
) -> list[ChunkDraft]:
    if max_chunk_tokens < 32:
        raise ValueError("max_chunk_tokens must be at least 32.")

    source = parsed.source_bytes
    root = parsed.root

    drafts: list[ChunkDraft] = []

    def append_bounded(
        draft: ChunkDraft,
        parent_index: int | None,
    ) -> int:
        draft.parent_index = parent_index
        bounded = split_chunk(draft, max_chunk_tokens)

        first_index = len(drafts)
        drafts.extend(bounded)
        return first_index

    # 1. Module chunk. Large files are split too; the full oversized module
    # is not retained as an embedding candidate.
    module_content = source.decode("utf-8", errors="replace")

    module = make_chunk(
        chunk_type="module",
        name=parsed.path.split("/")[-1],
        qualified_name=parsed.path,
        signature=None,
        language=parsed.language,
        node=root,
        content=module_content,
        parent_index=None,
    )

    module_index = append_bounded(module, None)

    class_types = {
        "class_definition",
        "class_declaration",
        "abstract_class_declaration",
    }

    function_types = {
        "function_definition",
        "function_declaration",
        "generator_function_declaration",
    }

    method_types = {
        "method_definition",
    }

    def visit(
        node: Node,
        parent_index: int,
        class_name: str | None = None,
        callable_depth: int = 0,
    ) -> None:
        node_type = node.type

        # 2. Class extraction.
        if node_type in class_types:
            name = get_node_name(node, source) or "anonymous_class"
            qualified_name = (
                f"{class_name}.{name}" if class_name else name
            )
            content = get_node_text(node, source)

            draft = make_chunk(
                chunk_type="class",
                name=name,
                qualified_name=qualified_name,
                signature=get_signature(node, source),
                language=parsed.language,
                node=node,
                content=content,
                parent_index=parent_index,
            )

            class_index = append_bounded(draft, parent_index)

            for child in node.named_children:
                visit(
                    child,
                    class_index,
                    class_name=qualified_name,
                    callable_depth=callable_depth,
                )

            return

        # 3. Function and method extraction.
        if node_type in function_types | method_types:
            name = get_node_name(node, source) or "anonymous"

            is_method = (
                class_name is not None
                and callable_depth == 0
            )

            chunk_type = "method" if is_method else "function"
            qualified_name = (
                f"{class_name}.{name}" if class_name else name
            )
            content = get_node_text(node, source)

            draft = make_chunk(
                chunk_type=chunk_type,
                name=name,
                qualified_name=qualified_name,
                signature=get_signature(node, source),
                language=parsed.language,
                node=node,
                content=content,
                parent_index=parent_index,
            )

            function_index = append_bounded(draft, parent_index)

            for child in node.named_children:
                visit(
                    child,
                    function_index,
                    class_name=class_name,
                    callable_depth=callable_depth + 1,
                )

            return

        for child in node.named_children:
            visit(
                child,
                parent_index,
                class_name=class_name,
                callable_depth=callable_depth,
            )

    for child in root.named_children:
        visit(
            child,
            module_index,
            class_name=None,
            callable_depth=0,
        )

    return drafts
