from app.services.shared_indexing import index_shared_repository

REPOSITORY_ID = "351e9692-2eb0-4690-8803-40813853e12a"

if __name__ == "__main__":
    result = index_shared_repository.delay(REPOSITORY_ID)
    print("Shared indexing task submitted.")
    print("Celery task ID:", result.id)
    print("Watch the Celery worker terminal for progress.")