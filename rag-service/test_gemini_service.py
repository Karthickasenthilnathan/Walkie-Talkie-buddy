
from app.services.llm_service import generate_response

response = generate_response(
    "Explain what a Python dictionary is in exactly two sentences."
)

print("\n========== GEMINI RESPONSE ==========")
print(response)
