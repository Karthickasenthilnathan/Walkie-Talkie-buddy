
from app.services.code_parser import parse_source
from app.services.code_chunker import chunk_source


source = """
class Calculator:
    def add(self, a, b):
        return a + b

    def subtract(self, a, b):
        return a - b


def multiply(a, b):
    return a * b
"""

parsed = parse_source("calculator.py", source)

chunks = chunk_source(parsed)

for index, chunk in enumerate(chunks):
    print(f"\nChunk #{index}")
    print("Type:", chunk.chunk_type)
    print("Name:", chunk.name)
    print("Qualified name:", chunk.qualified_name)
    print("Parent index:", chunk.parent_index)
    print("Lines:", chunk.start_line, "-", chunk.end_line)
    print("Tokens:", chunk.token_count)
    print("Hash:", chunk.content_hash[:16])
    print("Content:\n", chunk.content)
