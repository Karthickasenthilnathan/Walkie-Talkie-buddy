
from app.services.embedding_service import (
    embed_code,
    embed_code_batch,
    embed_query,
)

code = """
def calculate_factorial(n):
    if n < 0:
        raise ValueError("Negative numbers not allowed")

    if n == 0:
        return 1

    return n * calculate_factorial(n - 1)
"""

print("Testing single code embedding...")

vector = embed_code(code)

print("Dimensions:", len(vector))
print("First 5 values:", vector[:5])

print("\nTesting batch embeddings...")

codes = [
    "def add(a, b): return a + b",
    "def subtract(a, b): return a - b",
]

vectors = embed_code_batch(codes)

print("Number of embeddings:", len(vectors))
print("Dimensions per embedding:", [len(v) for v in vectors])

print("\nTesting query embedding...")

query_vector = embed_query("How is factorial calculated?")

print("Query dimensions:", len(query_vector))

print("\nAll embedding tests completed!")
